// Read-only, repeatable page benchmarks for task 15 on the first 1M games.
// Run: mongosh mongodb://localhost:27017/chessmaster_1m --quiet --file database/benchmarks/levl_1m/mongo_move_pages.js
const collection = db.getSiblingDB("chessmaster_1m").game_moves;

const cases = [
  {
    name: "first_three_moves_page",
    filter: {
      "moves.0.san": "d4",
      "moves.1.san": "d5",
      "moves.2.san": "Nc3"
    }
  },
  {
    name: "specific_turn_page",
    filter: {
      moves: {
        $elemMatch: { move_number: 3, color: "black", san: "Nf6" }
      }
    }
  }
];

function stageNames(plan, names = []) {
  if (!plan || typeof plan !== "object") return names;
  if (typeof plan.stage === "string") names.push(plan.stage);
  for (const key of ["inputStage", "innerStage", "outerStage", "queryPlan"]) {
    stageNames(plan[key], names);
  }
  if (Array.isArray(plan.inputStages)) {
    for (const stage of plan.inputStages) stageNames(stage, names);
  }
  return [...new Set(names)];
}

print(JSON.stringify({ event: "dataset", database: db.getName(), documents: collection.estimatedDocumentCount(), indexes: collection.getIndexes().map(index => index.name) }));

for (const testCase of cases) {
  for (let run = 0; run <= 3; run++) {
    const explanation = collection.find(testCase.filter).limit(10).explain("executionStats");
    const stats = explanation.executionStats;
    print(JSON.stringify({
      event: "page_explain",
      case: testCase.name,
      run: run === 0 ? "warmup" : run,
      executionTimeMillis: stats.executionTimeMillis,
      nReturned: stats.nReturned,
      totalDocsExamined: stats.totalDocsExamined,
      totalKeysExamined: stats.totalKeysExamined,
      stages: stageNames(explanation.queryPlanner.winningPlan)
    }));
  }
}
