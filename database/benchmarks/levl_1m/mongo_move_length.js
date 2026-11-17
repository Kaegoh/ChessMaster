// Read-only speed and result checks for the existing move-length pipeline.
const collection = db.getSiblingDB("chessmaster_1m").game_moves;
const line = { "moves.0.san": "d4", "moves.1.san": "d5", "moves.2.san": "Nc3" };
const turn = { moves: { $elemMatch: { move_number: 3, color: "black", san: "Nf6" } } };

function pipeline({ min, max, direction, filter = {} }) {
  const stages = [
    { $match: filter },
    { $project: { moveCount: { $ceil: { $divide: [{ $size: "$moves" }, 2] } } } }
  ];
  if (min !== undefined || max !== undefined) {
    const range = {};
    if (min !== undefined) range.$gte = min;
    if (max !== undefined) range.$lte = max;
    stages.push({ $match: { moveCount: range } });
  }
  stages.push({ $sort: { moveCount: direction, _id: 1 } }, { $limit: 5 });
  return stages;
}

const cases = [
  { name: "shortest_any_length", args: { direction: 1 } },
  { name: "shortest_18_to_22", args: { min: 18, max: 22, direction: 1 } },
  { name: "longest_18_to_22", args: { min: 18, max: 22, direction: -1 } },
  { name: "combined_line_turn_length_19", args: { min: 19, max: 19, direction: 1, filter: { ...line, ...turn } } }
];

for (const testCase of cases) {
  print(JSON.stringify({ event: "length_start", case: testCase.name }));
  const start = Date.now();
  try {
    const rows = collection.aggregate(pipeline(testCase.args), { maxTimeMS: 120000 }).toArray();
    print(JSON.stringify({
      event: "length_result",
      case: testCase.name,
      elapsedMs: Date.now() - start,
      nReturned: rows.length,
      examples: rows.map(row => ({ gameId: row._id, moveCount: row.moveCount }))
    }));
  } catch (error) {
    print(JSON.stringify({ event: "length_error", case: testCase.name, elapsedMs: Date.now() - start, error: error.message }));
  }
}
