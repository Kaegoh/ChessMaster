-- Read-only task 15 checks for exact time control, ECO range, and has analysis.
-- Fixed newest-first page and live count; one warmup plus three measured runs.
DO $benchmark$
DECLARE
    labels text[] := ARRAY['exact_time_180_0', 'eco_B20_B29', 'has_analysis'];
    filters text[] := ARRAY[
        'tc.notation = ''180+0''',
        'o.eco BETWEEN ''B20'' AND ''B29''',
        'g.analysis_available IS TRUE'
    ];
    count_queries text[] := ARRAY[
        $q$SELECT count(*) FROM games g JOIN time_control tc USING (time_control_id) WHERE g.import_state='ready' AND g.result<>'*' AND tc.notation='180+0'$q$,
        $q$SELECT count(*) FROM games g JOIN opening o USING (opening_id) WHERE g.import_state='ready' AND g.result<>'*' AND o.eco BETWEEN 'B20' AND 'B29'$q$,
        $q$SELECT count(*) FROM games g WHERE g.import_state='ready' AND g.result<>'*' AND g.analysis_available IS TRUE$q$
    ];
    page_template text := $page$
        SELECT g.game_id, g.result, g.termination, g.played_at,
               g.analysis_available, o.eco, o.name AS opening_name,
               tc.notation AS time_control,
               wp.username AS white_username, gpw.rating AS white_rating,
               bp.username AS black_username, gpb.rating AS black_rating
        FROM games g
        JOIN game_player gpw ON g.game_id=gpw.game_id AND gpw.color='white'
        JOIN players wp ON gpw.player_id=wp.player_id
        JOIN game_player gpb ON g.game_id=gpb.game_id AND gpb.color='black'
        JOIN players bp ON gpb.player_id=bp.player_id
        LEFT JOIN opening o ON g.opening_id=o.opening_id
        LEFT JOIN time_control tc ON g.time_control_id=tc.time_control_id
        WHERE g.import_state='ready' AND g.result<>'*' AND (%s)
        ORDER BY g.played_at DESC, g.game_id DESC LIMIT 10 OFFSET 0
    $page$;
    plan json;
    matches bigint;
    i integer;
    run_number integer;
BEGIN
    RAISE NOTICE 'Levl remaining 1M search benchmark, database=%', current_database();
    FOR i IN 1..array_length(labels, 1) LOOP
        EXECUTE count_queries[i] INTO matches;
        RAISE NOTICE 'matches|%|%', labels[i], matches;
        FOR run_number IN 0..3 LOOP
            EXECUTE 'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' ||
                    format(page_template, filters[i]) INTO plan;
            RAISE NOTICE 'page|%|run=%|execution_ms=%|planning_ms=%|rows=%',
                labels[i], run_number, plan->0->>'Execution Time',
                plan->0->>'Planning Time', plan->0->'Plan'->>'Actual Rows';
        END LOOP;
        FOR run_number IN 0..3 LOOP
            EXECUTE 'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' || count_queries[i] INTO plan;
            RAISE NOTICE 'count|%|run=%|execution_ms=%|planning_ms=%',
                labels[i], run_number, plan->0->>'Execution Time',
                plan->0->>'Planning Time';
        END LOOP;
    END LOOP;
END;
$benchmark$;
