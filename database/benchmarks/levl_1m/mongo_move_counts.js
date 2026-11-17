// Read-only live-count checks for the move filters tested on 1M documents.
// Each count has a two-minute limit so an unsuitable plan cannot run forever.
const collection = db.getSiblingDB("chessmaster_1m").game_moves;
const line = {
  "moves.0.san": "d4",
  "moves.1.san": "d5",
  "moves.2.san": "Nc3"
};
const turn = {
  moves: { $elemMatch: { move_number: 3, color: "black", san: "Nf6" } }
};

const cases = [
  { name: "first_three_moves_count", filter: line, options: { maxTimeMS: 120000 } },
  { name: "specific_turn_count_default", filter: turn, options: { maxTimeMS: 120000 } },
  { name: "specific_turn_count_natural", filter: turn, options: { maxTimeMS: 120000, hint: { $natural: 1 } } }
];

for (const testCase of cases) {
  print(JSON.stringify({ event: "count_start", case: testCase.name }));
  const start = Date.now();
  try {
    const matches = collection.countDocuments(testCase.filter, testCase.options);
    print(JSON.stringify({ event: "count_result", case: testCase.name, matches, elapsedMs: Date.now() - start }));
  } catch (error) {
    print(JSON.stringify({ event: "count_error", case: testCase.name, elapsedMs: Date.now() - start, error: error.message }));
  }
}
