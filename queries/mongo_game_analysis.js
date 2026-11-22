// Move-quality and clock analytics computed inside MongoDB: the two aggregation pipelines behind
//   GET /api/games/{id}/analysis      and      GET /api/players/{username}/analysis
// (the backend builds the same stages in backend/app/analysis.py).
//
// Run the demo (read only):
//   mongosh "mongodb://localhost:27017/chessmaster" --quiet --file queries/mongo_game_analysis.js
// Or load it and call the functions yourself:
//   mongosh "mongodb://localhost:27017/chessmaster"
//   > load("queries/mongo_game_analysis.js")
//   > printjson(gameAnalysis("nwkUzyIK"))
//   > printjson(playerAnalysis([{id: "nwkUzyIK", colour: "white", timeClass: "rapid"}]))
// playerAnalysis takes the player's analysed games with the colour they had in each; in the application
// that list comes from PostgreSQL (game_player), which is the only thing MongoDB does not know.
//
// Definitions (Lichess): win chance = 50 + 50 * (2 / (1 + exp(-0.00368208 * cp)) - 1) with cp clamped to
// +-1000 and a forced mate counted as +-1000 cp and 100% / 0%; a move is an inaccuracy, mistake or blunder
// when the mover's win chance drops by 5, 10 or 15 points; accuracy of a move =
// 103.1668 * exp(-0.04354 * drop) - 3.1669; ACPL = mean centipawns lost. The start position is +15 cp.
// A ply is judged only when it and the ply before it both have an evaluation.

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const START_CP = 15;
const winOf = (cp) => ({$add: [50, {$multiply: [50, {$subtract: [
    {$divide: [2, {$add: [1, {$exp: {$multiply: [-0.00368208, cp]}}]}]}, 1]}]}]});
const START_WIN = 50 + 50 * (2 / (1 + Math.exp(-0.00368208 * START_CP)) - 1);

// {cp} or {mate} -> cp clamped to +-1000 and wp, White's win chance
function scoreFields(ev) {
    const mate = ev + ".mate", cp = ev + ".cp";
    const clamped = {$max: [-1000, {$min: [1000, cp]}]};
    return {
        cp: {$switch: {branches: [
            {case: {$gt: [mate, 0]}, then: 1000},
            {case: {$lt: [{$ifNull: [mate, 0]}, 0]}, then: -1000},
            {case: {$isNumber: cp}, then: clamped}
        ], default: null}},
        wp: {$switch: {branches: [
            {case: {$gt: [mate, 0]}, then: 100},
            {case: {$lt: [{$ifNull: [mate, 0]}, 0]}, then: 0},
            {case: {$isNumber: cp}, then: winOf(clamped)}
        ], default: null}}
    };
}

// What the move cost its mover; sign is +1 for White, -1 for Black (scores are from White's side)
function qualityFields(sign) {
    const known = {$and: [{$isNumber: "$wp"}, {$isNumber: "$prev_wp"}]};
    const loss = {$multiply: [sign, {$subtract: ["$prev_wp", "$wp"]}]};
    return {
        loss: {$cond: [known, loss, null]},
        cp_loss: {$cond: [known, {$max: [0, {$multiply: [sign, {$subtract: ["$prev_cp", "$cp"]}]}]}, null]},
        accuracy: {$cond: [known, {$max: [0, {$min: [100, {$subtract: [
            {$multiply: [103.1668, {$exp: {$multiply: [-0.04354, {$max: [0, loss]}]}}]}, 3.1669]}]}]}, null]}
    };
}

const JUDGEMENT = {$switch: {branches: [
    {case: {$not: [{$isNumber: "$loss"}]}, then: null},
    {case: {$gte: ["$loss", 15]}, then: "blunder"},
    {case: {$gte: ["$loss", 10]}, then: "mistake"},
    {case: {$gte: ["$loss", 5]}, then: "inaccuracy"}
], default: null}};
// The reusable core. Input: one document per ply. Adds cp, wp, score, prev_cp, prev_wp, prev_score, loss,
// cp_loss, accuracy and judgement; the previous ply's score comes from $setWindowFields with $shift.
//   evaluation: path of the ply's stored score; ply: path of the ply number; partitionBy: the game;
//   whiteMoved: boolean expression; standardStart: boolean expression (ply 1 is compared with +15 cp)
function moveLossStages({evaluation, ply, partitionBy, whiteMoved, standardStart = true}) {
    const first = {$and: [standardStart, {$eq: ["$ply_no", 1]}]};
    const adjacent = {$eq: ["$prev_ply", {$subtract: ["$ply_no", 1]}]};
    const previous = (field, start) => ({$cond: [first, start, {$cond: [adjacent, field, null]}]});
    return [
        {$set: {ply_no: ply, ...scoreFields(evaluation)}},
        {$set: {score: {$switch: {branches: [
            {case: {$not: [{$isNumber: "$cp"}]}, then: null},
            {case: {$isNumber: evaluation + ".mate"}, then: {mate: evaluation + ".mate"}}
        ], default: {cp: evaluation + ".cp"}}}}},
        {$setWindowFields: {partitionBy, sortBy: {ply_no: 1}, output: {
            prev_cp: {$shift: {output: "$cp", by: -1, default: null}},
            prev_wp: {$shift: {output: "$wp", by: -1, default: null}},
            prev_score: {$shift: {output: "$score", by: -1, default: null}},
            prev_ply: {$shift: {output: "$ply_no", by: -1, default: null}}
        }}},
        {$set: {prev_cp: previous("$prev_cp", START_CP), prev_wp: previous("$prev_wp", START_WIN),
                prev_score: previous("$prev_score", {cp: {$literal: START_CP}})}},
        {$set: qualityFields({$cond: [whiteMoved, 1, -1]})},
        {$set: {judgement: JUDGEMENT}}
    ];
}

const count = (judgement) => ({$sum: {$cond: [{$eq: ["$judgement", judgement]}, 1, 0]}});

// One game: every ply with its judgement, win chance lost and seconds spent, a summary per colour, and the
// three biggest win-chance swings (critical moments)
function gameAnalysis(gameId) {
    return db.game_moves.aggregate([
        // 1. The game, by primary key
        {$match: {_id: gameId}},
        // 2. Only what is needed from each move; "base+increment" from the PGN header
        {$project: {
            moves: {$map: {input: "$moves", as: "m", in: {
                ply: "$$m.ply", color: "$$m.color", san: "$$m.san", clock: {$ifNull: ["$$m.clock_ms", null]}}}},
            standard: {$eq: ["$initial_fen", START_FEN]},
            tc: {$regexFind: {input: {$ifNull: ["$source_headers.TimeControl", ""]}, regex: "^(\\d{1,6})\\+(\\d{1,5})$"}}
        }},
        {$set: {
            base: {$cond: ["$tc", {$multiply: [1000, {$toLong: {$arrayElemAt: ["$tc.captures", 0]}}]}, null]},
            inc: {$cond: ["$tc", {$multiply: [1000, {$toLong: {$arrayElemAt: ["$tc.captures", 1]}}]}, null]}
        }},
        // 3. Join the engine scores
        {$lookup: {from: "game_analysis", localField: "_id", foreignField: "_id", as: "analysis"}},
        {$set: {evals: {$ifNull: [{$first: "$analysis.evaluations"}, []]}}},
        // 4. One document per ply
        {$unwind: "$moves"},
        // 5. This ply's evaluation, if the source has one
        {$set: {ev: {$first: {$filter: {input: "$evals", as: "e", cond: {$eq: ["$$e.ply", "$moves.ply"]}}}}}},
        {$unset: ["evals", "analysis", "tc"]},
        // 6. The reusable block: previous score, loss, accuracy, judgement
        ...moveLossStages({evaluation: "$ev", ply: "$moves.ply", partitionBy: "$_id",
                           whiteMoved: {$eq: ["$moves.color", "white"]}, standardStart: "$standard"}),
        // 7. Window per colour: the same player's previous clock
        {$setWindowFields: {partitionBy: "$moves.color", sortBy: {"moves.ply": 1}, output: {
            prev_clock: {$shift: {output: "$moves.clock", by: -1, default: null}},
            nth: {$documentNumber: {}}
        }}},
        // 8. Per-move figures; a player's first move is measured from the base time
        {$set: {before: {$cond: [{$eq: ["$nth", 1]}, "$base", "$prev_clock"]}}},
        {$set: {
            spent: {$cond: [
                {$and: [{$isNumber: "$before"}, {$isNumber: "$moves.clock"}, {$isNumber: "$inc"}]},
                {$divide: [{$max: [0, {$subtract: [
                    {$add: ["$before", {$cond: [{$eq: ["$nth", 1]}, 0, "$inc"]}]}, "$moves.clock"]}]}, 1000]},
                null]},
            trouble: {$and: [{$isNumber: "$before"}, {$isNumber: "$moves.clock"}, {$isNumber: "$base"},
                             {$lt: ["$before", {$multiply: [0.1, "$base"]}]}]}
        }},
        // 9. The ply list, one summary per colour and the critical moments from the same documents
        {$facet: {
            plies: [
                {$sort: {"moves.ply": 1}},
                {$project: {_id: 0, ply: "$moves.ply", colour: "$moves.color", san: "$moves.san", judgement: 1,
                            winLoss: {$cond: [{$isNumber: "$loss"}, {$round: [{$max: [0, "$loss"]}, 1]}, null]},
                            seconds: {$round: ["$spent", 1]}}}
            ],
            players: [
                {$group: {
                    _id: "$moves.color",
                    judgedMoves: {$sum: {$cond: [{$isNumber: "$loss"}, 1, 0]}},
                    accuracy: {$avg: "$accuracy"},
                    acpl: {$avg: "$cp_loss"},
                    inaccuracies: count("inaccuracy"), mistakes: count("mistake"), blunders: count("blunder"),
                    timedMoves: {$sum: {$cond: [{$isNumber: "$spent"}, 1, 0]}},
                    avgMoveSeconds: {$avg: "$spent"},
                    timeTroubleMoves: {$sum: {$cond: ["$trouble", 1, 0]}},
                    longestThink: {$top: {sortBy: {spent: -1, "moves.ply": 1},
                                          output: {ply: "$moves.ply", san: "$moves.san", seconds: "$spent"}}}
                }},
                {$set: {accuracy: {$round: ["$accuracy", 1]}, acpl: {$round: ["$acpl", 1]},
                        avgMoveSeconds: {$round: ["$avgMoveSeconds", 1]}}}
            ],
            // The three biggest win-chance swings among the judged moves, the earlier ply first on a tie
            critical: [
                {$match: {judgement: {$ne: null}}},
                {$group: {_id: null, moments: {$topN: {
                    n: 3, sortBy: {loss: -1, "moves.ply": 1},
                    output: {ply: "$moves.ply", san: "$moves.san", colour: "$moves.color", judgement: "$judgement",
                             winLoss: {$round: ["$loss", 1]}, before: "$prev_score", after: "$score"}}}}}
            ]
        }}
    ]).toArray()[0];
}

// One player over many games. games: [{id, colour: "white"|"black", timeClass}]
function playerAnalysis(games) {
    const ids = games.map((g) => g.id);
    const at = {$indexOfArray: [ids, "$_id"]};
    const perGame = {$group: {
        _id: "$_id", colour: {$first: "$colour"}, timeClass: {$first: "$timeClass"},
        moves: {$sum: 1}, accuracy: {$avg: "$accuracy"}, acpl: {$avg: "$cp_loss"},
        inaccuracies: count("inaccuracy"), mistakes: count("mistake"), blunders: count("blunder")
    }};
    const overGames = {
        games: {$sum: 1}, moves: {$sum: "$moves"}, accuracy: {$avg: "$accuracy"}, acpl: {$avg: "$acpl"},
        inaccuracies: {$avg: "$inaccuracies"}, mistakes: {$avg: "$mistakes"}, blunders: {$avg: "$blunders"}
    };
    const rounded = {$set: {
        accuracy: {$round: ["$accuracy", 1]}, acpl: {$round: ["$acpl", 1]}, inaccuracies: {$round: ["$inaccuracies", 2]},
        mistakes: {$round: ["$mistakes", 2]}, blunders: {$round: ["$blunders", 2]}}};
    const gameOut = {$set: {accuracy: {$round: ["$accuracy", 1]}, acpl: {$round: ["$acpl", 1]}}};
    const pick = {gameId: "$_id", accuracy: "$accuracy", acpl: "$acpl", moves: "$moves"};
    return db.game_analysis.aggregate([
        // 1. The player's analysed games, by primary key
        {$match: {_id: {$in: ids}}},
        // 2. Attach the colour and time class PostgreSQL supplied
        {$set: {colour: {$arrayElemAt: [games.map((g) => g.colour), at]},
                timeClass: {$arrayElemAt: [games.map((g) => g.timeClass ?? null), at]}}},
        // 3. One document per evaluated ply
        {$unwind: "$evaluations"},
        {$project: {colour: 1, timeClass: 1, evaluations: 1}},
        // 4. The reusable block (White moves on odd plies)
        ...moveLossStages({evaluation: "$evaluations", ply: "$evaluations.ply", partitionBy: "$_id",
                           whiteMoved: {$eq: [{$mod: ["$evaluations.ply", 2]}, 1]}}),
        // 5. The player's own moves that could be judged
        {$match: {$expr: {$and: [
            {$isNumber: "$loss"},
            {$eq: ["$colour", {$cond: [{$eq: [{$mod: ["$ply_no", 2]}, 1]}, "white", "black"]}]}
        ]}}},
        // 6. Game phase (opening to ply 20, middlegame to ply 60)
        {$set: {
            phase: {$switch: {branches: [
                {case: {$lte: ["$ply_no", 20]}, then: "opening"},
                {case: {$lte: ["$ply_no", 60]}, then: "middlegame"}
            ], default: "endgame"}}
        }},
        // 7. Every view of the same moves in one pass
        {$facet: {
            games: [perGame, gameOut],
            overall: [perGame, {$group: {_id: null, ...overGames}}, rounded],
            byColour: [perGame, {$group: {_id: "$colour", ...overGames}}, rounded],
            byTimeClass: [perGame, {$group: {_id: "$timeClass", ...overGames}}, rounded, {$sort: {games: -1, _id: 1}}],
            // Histogram of moves by win chance lost: best, good, inaccuracy, mistake, blunder
            quality: [{$bucket: {groupBy: {$max: [0, "$loss"]}, boundaries: [0, 2, 5, 10, 15, 101],
                                 default: "other", output: {moves: {$sum: 1}}}}],
            byPhase: [{$group: {_id: "$phase", moves: {$sum: 1}, accuracy: {$avg: "$accuracy"},
                                acpl: {$avg: "$cp_loss"}, blunders: count("blunder")}}, gameOut],
            // Best and worst game by accuracy, among games with at least 10 judged moves
            extremes: [perGame, gameOut, {$match: {moves: {$gte: 10}}},
                       {$group: {_id: null,
                                 best: {$top: {sortBy: {accuracy: -1, _id: 1}, output: pick}},
                                 worst: {$top: {sortBy: {accuracy: 1, _id: 1}, output: pick}}}}]
        }}
    ]).toArray()[0];
}

// Demo, skipped when the file is loaded with `var NO_DEMO = true` set first
if (typeof NO_DEMO === "undefined") {
    const sample = db.game_analysis.findOne({}, {_id: 1});
    if (!sample) throw new Error("No analysed game found");
    const game = gameAnalysis(sample._id);
    print(`Game ${sample._id}: summary per colour`);
    printjson(game.players);
    print("Critical moments:");
    printjson(game.critical[0]?.moments ?? []);
    print(`Judged moves: ${game.plies.filter((p) => p.judgement).length}`);

    // A player's games without PostgreSQL: the 300 first analysed games, grouped by the names in their PGN headers
    const ids = db.game_analysis.find({}, {_id: 1}).limit(300).toArray().map((d) => d._id);
    const heads = db.game_moves.find({_id: {$in: ids}}, {"source_headers.White": 1, "source_headers.Black": 1}).toArray();
    const seen = {};
    for (const h of heads) {
        for (const [colour, name] of [["white", h.source_headers?.White], ["black", h.source_headers?.Black]]) {
            if (name) (seen[name] ??= []).push({id: h._id, colour, timeClass: null});
        }
    }
    const [name, games] = Object.entries(seen).sort((a, b) => b[1].length - a[1].length)[0];
    const player = playerAnalysis(games);
    print(`Player ${name}: ${games.length} analysed game(s) in the sample`);
    printjson({overall: player.overall, byColour: player.byColour, quality: player.quality, byPhase: player.byPhase});
}
