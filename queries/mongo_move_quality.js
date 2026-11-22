// "Common mistakes" in the opening explorer: what each opening move costs on average, computed inside MongoDB
// over every engine-analysed game and written to the collection move_quality (MongoDB migration 005) with
// $merge. The application runs the same stages from backend/app/analysis.py (move_quality_pipeline) through
// database/importer/build_move_quality.py; GET /api/explorer then reads move_quality by _id.
//
// Run the demo from the project folder (read only: it runs the pipeline without its $merge stage on the
// first 5,000 analysed games, then prints what the collection holds for the start position):
//   mongosh "mongodb://localhost:27017/chessmaster" --quiet --file queries/mongo_move_quality.js
// Or load it and call the functions yourself:
//   mongosh "mongodb://localhost:27017/chessmaster"
//   > var NO_DEMO = true; load("queries/mongo_move_quality.js")
//   > db.game_analysis.aggregate(moveQualityPipeline({minGames: 30}).slice(0, -1), {allowDiskUse: true})
//   > buildMoveQuality(30)        // writes: the full rebuild, about 40 s on the 1M set
//
// The win-chance loss of a move comes from moveLossStages() in queries/mongo_game_analysis.js (Lichess's
// formulas, see that file); this file only joins the moves, groups and stores.
//   Cost of a move in one game = max(0, the mover's win chance before the move - after it), in points.
//   A move is judged only when its ply and the ply before both have an evaluation (ply 1 is compared with
//   the start position, +15 cp). Moves at plies 1 to 21 are counted: the depth the explorer precomputes.
//   A game counts once per (position, move), with its first occurrence.

const demoWanted = typeof NO_DEMO === "undefined";
if (typeof moveLossStages === "undefined") {
    // Only the functions of the game-analysis file are wanted here, not its demo
    globalThis.NO_DEMO = true;
    load("queries/mongo_game_analysis.js");
}

const MOVE_QUALITY_PLIES = 21;

function moveQualityPipeline({plies = MOVE_QUALITY_PLIES, minGames = 30, builtAt = new Date(), into = "move_quality"} = {}) {
    const countOf = (judgement) => ({$sum: {$cond: [{$eq: ["$first.judgement", judgement]}, 1, 0]}});
    return [
        // 1. Only the opening's evaluations
        {$project: {evaluations: {$filter: {input: "$evaluations", as: "e", cond: {$lte: ["$$e.ply", plies]}}}}},
        // 2. Join the game's first moves from game_moves (same _id): position before, move, mover
        {$lookup: {from: "game_moves", localField: "_id", foreignField: "_id", as: "game", pipeline: [
            {$project: {_id: 0, standard: {$eq: ["$initial_fen", START_FEN]},
                        moves: {$map: {input: {$slice: ["$moves", plies]}, as: "m", in: {
                            p: "$$m.position_before", m: "$$m.uci", san: "$$m.san", color: "$$m.color"}}}}}
        ]}},
        {$set: {game: {$first: "$game"}}},
        // 3. Pair every evaluation with the move of its ply (plies are contiguous from 1: ply n is element n - 1)
        {$project: {standard: "$game.standard", at: {$map: {input: "$evaluations", as: "e", in: {
            ev: "$$e", mv: {$arrayElemAt: ["$game.moves", {$subtract: ["$$e.ply", 1]}]}}}}}},
        // 4. One document per evaluated ply
        {$unwind: "$at"},
        // 5. The reusable block: the score before the move by $setWindowFields/$shift, then loss and judgement
        ...moveLossStages({evaluation: "$at.ev", ply: "$at.ev.ply", partitionBy: "$_id",
                           whiteMoved: {$eq: ["$at.mv.color", "white"]}, standardStart: "$standard"}),
        // 6. Judged moves only
        {$match: {loss: {$type: "number"}, "at.mv.m": {$type: "string"}}},
        // 7. Each game once per (position, move): its first occurrence
        {$group: {_id: {g: "$_id", p: "$at.mv.p", m: "$at.mv.m"}, first: {$top: {
            sortBy: {ply_no: 1},
            output: {san: "$at.mv.san", loss: {$max: [0, "$loss"]}, cp_loss: "$cp_loss", judgement: "$judgement"}}}}},
        // 8. All games together, by position and move: transpositions meet here
        {$group: {
            _id: {p: "$_id.p", m: "$_id.m"},
            san: {$first: "$first.san"},
            games: {$sum: 1},
            avg_loss: {$avg: "$first.loss"},
            avg_cp_loss: {$avg: "$first.cp_loss"},
            inaccuracies: countOf("inaccuracy"), mistakes: countOf("mistake"), blunders: countOf("blunder")
        }},
        // 9. Enough games for the average to mean something
        {$match: {games: {$gte: minGames}}},
        {$set: {avg_loss: {$round: ["$avg_loss", 2]}, avg_cp_loss: {$round: ["$avg_cp_loss", 1]}, built_at: builtAt}},
        // 10. Upsert into the collection by _id
        {$merge: {into, on: "_id", whenMatched: "replace", whenNotMatched: "insert"}}
    ];
}

// The full rebuild: run the pipeline, then remove what an earlier build left behind (documents the $merge did
// not touch keep their older stamp)
function buildMoveQuality(minGames = 30) {
    if (db.getCollectionInfos({name: "move_quality"}).length === 0) {
        throw new Error("Apply database/mongodb/migrations/005_move_quality.js first.");
    }
    const builtAt = new Date();
    db.game_analysis.aggregate(moveQualityPipeline({minGames, builtAt}), {allowDiskUse: true}).toArray();
    const stale = db.move_quality.deleteMany({built_at: {$ne: builtAt}}).deletedCount;
    return {documents: db.move_quality.countDocuments({}), staleRemoved: stale, builtAt};
}

if (demoWanted) {
    const line = (d) => `${d.san.padEnd(6)} ${String(d.games).padStart(7)}   ${(d.avg_loss.toFixed(1) + "%").padStart(11)}   `
        + `${(d.avg_cp_loss.toFixed(0) + " cp").padStart(8)}   ${`${d.inaccuracies}/${d.mistakes}/${d.blunders}`.padStart(13)}   ${d._id.p}`;
    const head = "move   analysed    win chance   avg loss   inaccuracies/   position before the move\n"
               + "          games   lost (avg)              mist./blunders";
    print("Pipeline without $merge over the first 5,000 analysed games: the costliest moves played in 20+ of them");
    print(head);
    db.game_analysis.aggregate([
        {$limit: 5000},
        ...moveQualityPipeline({minGames: 20}).slice(0, -1),
        {$sort: {avg_loss: -1, games: -1}},
        {$limit: 8}
    ], {allowDiskUse: true}).forEach((d) => print(line(d)));

    const stored = db.move_quality.estimatedDocumentCount();
    print(`\nmove_quality holds ${stored} (position, move) documents` + (stored ? "; the start position:" : " (run build_move_quality.py)"));
    if (stored) {
        print(head);
        db.move_quality.find({"_id.p": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"})
            .sort({games: -1}).limit(10).forEach((d) => print(line(d)));
        print("\nThe costliest common moves (200+ analysed games):");
        print(head);
        db.move_quality.find({games: {$gte: 200}}).sort({avg_loss: -1}).limit(5).forEach((d) => print(line(d)));
    }
}
