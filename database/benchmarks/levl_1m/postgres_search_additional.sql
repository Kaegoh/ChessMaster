-- Read-only task 15 checks for existing teammate search filters on chessmaster_1m.
-- Fixed-parameter equivalents of the newest-first page and live-count queries.
-- The original files use dynamic CASE sort expressions for backend parameters.
-- One warmup plus three measured EXPLAIN runs per page/count case.
DO $benchmark$
DECLARE
    labels text[] := ARRAY[
        'rating_white_1500_1999',
        'rating_average_1500_1999',
        'date_2025_01_01_utc',
        'result_white_wins',
        'termination_time_forfeit'
    ];
    page_template text := $page$
        SELECT g.game_id, g.result, g.termination, g.played_at,
               g.analysis_available, o.eco, o.name AS opening_name,
               tc.notation AS time_control,
               wp.username AS white_username, gpw.rating AS white_rating,
               bp.username AS black_username, gpb.rating AS black_rating
        FROM games g
        JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white'
        JOIN players wp ON gpw.player_id = wp.player_id
        JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black'
        JOIN players bp ON gpb.player_id = bp.player_id
        LEFT JOIN opening o ON g.opening_id = o.opening_id
        LEFT JOIN time_control tc ON g.time_control_id = tc.time_control_id
        WHERE g.import_state = 'ready' AND g.result <> '*'
          AND (%s)
        ORDER BY g.played_at DESC, g.game_id DESC
        LIMIT 10 OFFSET 0
    $page$;
    page_filters text[] := ARRAY[
        'gpw.rating IS NOT NULL AND gpb.rating IS NOT NULL AND gpw.rating BETWEEN 1500 AND 1999',
        'gpw.rating IS NOT NULL AND gpb.rating IS NOT NULL AND ((gpw.rating + gpb.rating) / 2) BETWEEN 1500 AND 1999',
        'g.played_at >= ''2025-01-01 00:00:00+00''::timestamptz AND g.played_at <= ''2025-01-01 23:59:59+00''::timestamptz',
        'g.result = ''1-0''',
        'g.termination ILIKE ''Time forfeit'''
    ];
    count_sql text[] := ARRAY[
        $q$SELECT count(*) FROM games g JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white' JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black' WHERE g.import_state = 'ready' AND g.result <> '*' AND gpw.rating IS NOT NULL AND gpb.rating IS NOT NULL AND gpw.rating BETWEEN 1500 AND 1999$q$,
        $q$SELECT count(*) FROM games g JOIN game_player gpw ON g.game_id = gpw.game_id AND gpw.color = 'white' JOIN game_player gpb ON g.game_id = gpb.game_id AND gpb.color = 'black' WHERE g.import_state = 'ready' AND g.result <> '*' AND gpw.rating IS NOT NULL AND gpb.rating IS NOT NULL AND ((gpw.rating + gpb.rating) / 2) BETWEEN 1500 AND 1999$q$,
        $q$SELECT count(*) FROM games g WHERE g.import_state = 'ready' AND g.result <> '*' AND g.played_at >= '2025-01-01 00:00:00+00'::timestamptz AND g.played_at <= '2025-01-01 23:59:59+00'::timestamptz$q$,
        $q$SELECT count(*) FROM games g WHERE g.import_state = 'ready' AND g.result = '1-0'$q$,
        $q$SELECT count(*) FROM games g WHERE g.import_state = 'ready' AND g.result <> '*' AND g.termination ILIKE 'Time forfeit'$q$
    ];
    plan json;
    matches bigint;
    i integer;
    run_number integer;
BEGIN
    RAISE NOTICE 'Levl 1M search benchmark, database=%', current_database();
    FOR i IN 1..array_length(labels, 1) LOOP
        EXECUTE count_sql[i] INTO matches;
        RAISE NOTICE 'matches|%|%', labels[i], matches;
        FOR run_number IN 0..3 LOOP
            EXECUTE 'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' ||
                    format(page_template, page_filters[i]) INTO plan;
            RAISE NOTICE 'page|%|run=%|execution_ms=%|planning_ms=%|rows=%',
                labels[i], run_number, plan->0->>'Execution Time',
                plan->0->>'Planning Time', plan->0->'Plan'->>'Actual Rows';
        END LOOP;
        FOR run_number IN 0..3 LOOP
            EXECUTE 'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' || count_sql[i] INTO plan;
            RAISE NOTICE 'count|%|run=%|execution_ms=%|planning_ms=%',
                labels[i], run_number, plan->0->>'Execution Time',
                plan->0->>'Planning Time';
        END LOOP;
    END LOOP;
END;
$benchmark$;
