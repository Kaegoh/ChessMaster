// Fail before changing an existing schema
const collectionNames = ["game_moves", "game_analysis"];
for (const name of collectionNames) {
    if (db.getCollectionInfos({name}).length !== 0) {
        throw new Error(`Collection ${name} already exists. Review its schema before continuing.`);
    }
}

const integer = {bsonType: ["int", "long"]};
const nonblank = {bsonType: "string", pattern: "\\S"};
const hash = {bsonType: "string", pattern: "^[0-9a-f]{64}$"};
const move = {
    bsonType: "object",
    additionalProperties: false,
    required: ["ply", "move_number", "color", "san", "uci", "position_before"],
    properties: {
        ply: {...integer, minimum: 1},
        move_number: {...integer, minimum: 1},
        color: {enum: ["white", "black"]},
        san: nonblank,
        uci: {bsonType: "string", pattern: "^[a-h][1-8][a-h][1-8][qrbn]?$"},
        position_before: nonblank,
        clock_ms: {bsonType: ["int", "long", "null"], minimum: 0}
    }
};
const evaluation = {
    bsonType: "object",
    additionalProperties: false,
    required: ["ply"],
    properties: {
        ply: {...integer, minimum: 1},
        cp: {bsonType: ["int", "long", "null"]},
        mate: {bsonType: ["int", "long", "null"]}
    },
    oneOf: [
        {required: ["cp"], properties: {cp: integer, mate: {bsonType: "null"}}},
        {required: ["mate"], properties: {mate: integer, cp: {bsonType: "null"}}}
    ]
};

// Guard array expressions against malformed input
const contiguousMoves = {
    $cond: [
        {$isArray: "$moves"},
        {$eq: [
            {$map: {input: "$moves", as: "move", in: "$$move.ply"}},
            {$range: [1, {$add: [{$size: "$moves"}, 1]}]}
        ]},
        false
    ]
};
const distinctEvaluations = {
    $cond: [
        {$isArray: "$evaluations"},
        {$eq: [
            {$size: "$evaluations"},
            {$size: {$setUnion: [
                {$map: {input: "$evaluations", as: "evaluation", in: "$$evaluation.ply"}}, []
            ]}}
        ]},
        false
    ]
};

const movesSchema = {
    bsonType: "object",
    additionalProperties: false,
    required: ["_id", "schema_version", "content_hash", "initial_fen", "original_pgn", "moves"],
    properties: {
        _id: nonblank,
        schema_version: {bsonType: "int", enum: [1]},
        content_hash: hash,
        initial_fen: nonblank,
        original_pgn: nonblank,
        source_headers: {bsonType: "object", additionalProperties: {bsonType: "string"}},
        moves: {bsonType: "array", items: move}
    }
};
const analysisSchema = {
    bsonType: "object",
    additionalProperties: false,
    required: ["_id", "schema_version", "content_hash", "source", "score_perspective", "evaluations"],
    properties: {
        _id: nonblank,
        schema_version: {bsonType: "int", enum: [1]},
        content_hash: hash,
        source: {enum: ["pgn"]},
        score_perspective: {enum: ["white"]},
        evaluations: {bsonType: "array", minItems: 1, items: evaluation}
    }
};

for (const [name, schema, expression] of [
    ["game_moves", movesSchema, contiguousMoves],
    ["game_analysis", analysisSchema, distinctEvaluations]
]) {
    const result = db.createCollection(name, {
        validator: {$and: [{$jsonSchema: schema}, {$expr: expression}]},
        validationLevel: "strict",
        validationAction: "error",
        collation: {locale: "simple"}
    });
    if (!result.ok) throw new Error(`Could not create ${name}: ${JSON.stringify(result)}`);
}

db.game_moves.createIndex({"moves.position_before": 1}, {name: "position_before_lookup"});
db.game_moves.createIndex(
    {"moves.move_number": 1, "moves.color": 1, "moves.uci": 1},
    {name: "turn_move_lookup"}
);
print("Created game_moves and game_analysis with validators and indexes.");
