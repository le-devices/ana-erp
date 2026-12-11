%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Read side of observability (spec 019): what the studio screens show.
-module(ana_observability).
-export([health/0, sql_top/1, sql_detail/1, samples/1, program_performance/1, trace/1, perf_snapshot/1, budget/0]).

%% RF-019-01: current state per component, open incidents and recent changes.
health() ->
    States = ana_health:state(),
    {ok, Incidents} = ana_health:incidents(false),
    {ok, Events} = ana_health:history(72),
    {ok, #{components => [S#{component => C} || {C, S} <- lists:sort(maps:to_list(States))],
           incidents => Incidents, events => Events}}.

%% RF-019-07a: statements by total time (or by max), optionally of one program.
sql_top(F) ->
    Order = case maps:get(<<"order">>, F, <<"total">>) of
        <<"max">> -> "max_ms";
        <<"calls">> -> "calls";
        <<"mean">> -> "total_ms / GREATEST(calls, 1)";
        _ -> "total_ms"
    end,
    ana_db:rows(iolist_to_binary(
        ["SELECT hash, sql, calls, total_ms, max_ms, round(total_ms / GREATEST(calls, 1), 3) AS mean_ms, rows, "
         "  slow_calls, programs, first_seen, last_seen, plan_summary, plan_at "
         "FROM ana_system.sql_stat WHERE ($1::text IS NULL OR $1 = ANY(programs)) "
         "ORDER BY ", Order, " DESC LIMIT 100"]),
        [case maps:get(<<"program">>, F, <<>>) of <<>> -> null; P -> P end]).

sql_detail(Hash) ->
    case ana_db:one("SELECT * FROM ana_system.sql_stat WHERE hash = $1", [Hash]) of
        {ok, undefined} -> {error, not_found};
        {ok, R} ->
            {ok, Advice} = ana_db:rows("SELECT id, rule, severity, title, detail, suggestion, status FROM ana_system.advice "
                                       "WHERE target LIKE $1 || '%' OR evidence->>'hash' = $1 ORDER BY last_seen DESC", [Hash]),
            {ok, R#{<<"advice">> => Advice}};
        E -> E
    end.

%% Metric samples for charts (RF-019-02).
samples(Hours) ->
    ana_db:rows("SELECT at, node, metrics FROM ana_system.metric_sample "
                "WHERE at > now() - make_interval(hours => $1) ORDER BY at", [Hours]).

%% Development → program → Desempenho: static findings, its statements, last profile.
program_performance(Name) ->
    case ana_db:one("SELECT name, lint FROM ana_system.program WHERE name = $1", [Name]) of
        {ok, undefined} -> {error, not_found};
        {ok, #{<<"lint">> := Lint}} ->
            {ok, Sql} = sql_top(#{<<"program">> => Name}),
            {ok, Prof} = ana_db:one("SELECT execution_id::text AS execution_id, started_at, sql_ms, profile "
                                    "FROM ana_system.execution_trace WHERE program = $1 AND profile IS NOT NULL "
                                    "ORDER BY started_at DESC LIMIT 1", [Name]),
            {ok, #{lint => case Lint of null -> []; L -> L end, sql => Sql, profile => Prof}};
        E -> E
    end.

trace(Id) ->
    case ana_db:one("SELECT reason, sql_ms, events, profile FROM ana_system.execution_trace "
                    "WHERE execution_id = $1::text::uuid", [Id]) of
        {ok, R} -> R;
        _ -> undefined
    end.

%% Spec 083 (RF-083-02, D7): everything the nightly watch compares, in one read and with no writes: every measured
%% statement (with the sequential scans of its plan), the executions per program since a moment, the open advice,
%% the largest tables, the targets of the critical operations and the catalog of routines (spec 067, D14).
perf_snapshot(Since) ->
    {ok, Statements} = ana_db:rows(
        "SELECT hash, left(sql, 500) AS sql, calls, total_ms, round(total_ms / GREATEST(calls, 1), 3) AS mean_ms, max_ms, "
        "  rows, round(rows::numeric / GREATEST(calls, 1), 2) AS rows_per_call, programs, "
        "  COALESCE((SELECT jsonb_agg(jsonb_build_object('table', s->>'table', 'table_rows', s->'table_rows')) "
        "            FROM jsonb_array_elements(CASE jsonb_typeof(plan_summary->'seq_scans') WHEN 'array' "
        "                                      THEN plan_summary->'seq_scans' ELSE '[]' END) s), '[]') AS seq_scans "
        "FROM ana_system.sql_stat WHERE calls > 0 ORDER BY total_ms DESC LIMIT 2000", []),
    {ok, Executions} = executions(Since),
    {ok, Advice} = ana_db:rows("SELECT rule, target, severity, title, category FROM ana_system.advice WHERE status = 'open' "
                               "ORDER BY rule, target", []),
    {ok, Tables} = ana_db:rows(
        "SELECT schemaname || '.' || relname AS table, pg_total_relation_size(relid) AS bytes, n_live_tup AS live_rows, "
        "  seq_scan, seq_tup_read, idx_scan FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 100", []),
    %% Spec 067 (D14): the catalog the night's coverage is measured against — every active routine, whether it is in
    %% the menu and whether it writes (by itself or through what it uses).
    {ok, Programs} = ana_db:rows(
        "SELECT p.name, p.in_menu, (w.name IS NOT NULL) AS writes FROM ana_system.program p "
        "LEFT JOIN (SELECT ana_system.writing_programs() AS name) w ON w.name = p.name "
        "WHERE p.active AND p.kind = 'program' ORDER BY p.name", []),
    {ok, #{statements => Statements, executions => Executions, advice => Advice, tables => Tables,
           programs => Programs, budget => budget_file()}}.

%% Executions per program: how many, how many failed, and the time (only the finished ones have a duration).
executions(Since) ->
    ana_db:rows("SELECT program, count(*) AS runs, count(*) FILTER (WHERE status <> 'success') AS failed, "
                "  round(percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms)::numeric, 1) AS p50_ms, "
                "  round(percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)::numeric, 1) AS p95_ms, "
                "  round(avg(duration_ms), 1) AS mean_ms "
                "FROM ana_system.execution WHERE duration_ms IS NOT NULL "
                "  AND ($1::text IS NULL OR started_at >= $1::text::timestamptz) "
                "GROUP BY program ORDER BY program", [Since]).

%% D4 / RF-083-05: the targets of the critical operations (the file the battery measures against), each with what
%% this installation measured in the last 7 days.
budget() ->
    case budget_file() of
        null -> {ok, #{operations => []}};
        #{<<"operations">> := Ops} = B ->
            Week = calendar:system_time_to_rfc3339(erlang:system_time(second) - 7 * 86400, [{offset, "Z"}]),
            {ok, Rows} = executions(list_to_binary(Week)),
            ByProgram = maps:from_list([{maps:get(<<"program">>, R), R} || R <- Rows]),
            {ok, #{note => maps:get(<<"note">>, B, null),
                   operations => [Op#{<<"key">> => K, <<"measured">> => maps:get(maps:get(<<"program">>, Op), ByProgram, null)}
                                  || {K, Op} <- lists:sort(maps:to_list(Ops))]}}
    end.

budget_file() ->
    case file:read_file(filename:join(code:priv_dir(ana), "performance_budget.json")) of
        {ok, B} -> json:decode(B);
        _ -> null
    end.
