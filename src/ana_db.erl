%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% PostgreSQL connection pools and query helpers (spec 001).
%%
%% - RF-001-02: pool size configurable (ANA_DB_POOL / ANA_DB_POOL_EXEC).
%% - RNF-001-07: waits for the database at startup with exponential backoff.
%% - RNF-001-08: a connection whose client died returns only after ROLLBACK.
%% - RNF-001-09: prepared statements reused per connection.
-module(ana_db).
-behaviour(gen_server).

-include_lib("epgsql/include/epgsql.hrl").

-export([start_link/3, wait_for_database/0, connect/1, connect/2, connect_read/2, hosts/1]).
-export([with_connection/1, with_connection/3, checkout/2, checkin/2, transaction/1,
         query/3, batch/3, squery/2, query_limited/3,
         rows/2, rows/3, one/2, exec/2, status/1, sql_error/1, bulk_tables/1, analyze_later/1,
         volume_pattern/1, calls_volume/2]).
-export([init/1, handle_call/3, handle_cast/2, handle_info/2, terminate/2]).

-define(CACHE, ana_stmt_cache).
-define(CACHE_MAX_PER_CONNECTION, 400).
%% L-030: after this many rows written, the connection's cached plans are stale (see replan_after/2).
-define(REPLAN_ROWS, 5000).
%% L-104: a loan that wrote at least this many rows checks, before its commit, whether a table it inserted into has
%% grown past what the planner knows of it (see growth_sql/0).
-define(GROWTH_ROWS, 100).
-define(CHECKOUT_TIMEOUT, 15000).
%% Spec 083 (D8): the time limit of the analysis run after a transaction that wrote in volume.
-define(ANALYZE_TIMEOUT_MS, 60000).

-record(st, {
    name :: atom(),
    config :: fun(() -> map()),
    free = [] :: [pid()],
    busy = #{} :: #{reference() => {pid(), pid(), reference()}}, % Mon => {Conn, Client, Ref}
    queue = queue:new() :: queue:queue(),
    size :: pos_integer(),
    open = 0 :: non_neg_integer(),
    refill :: reference() | undefined,      % single reconnection timer
    backoff = 250 :: pos_integer()          % exponential backoff (ms)
}).

%% ==========================================================================
%% API
%% ==========================================================================

%% Name: registered pool (ana_db = core; ana_db_exec = programs, restricted role).
start_link(Name, Config, Size) ->
    gen_server:start_link({local, Name}, ?MODULE, {Name, Config, Size}, []).

%% RNF-001-07
-spec wait_for_database() -> ok | {error, term()}.
wait_for_database() ->
    wait_for_database(500, erlang:monotonic_time(millisecond) + 60000).

wait_for_database(Wait, Deadline) ->
    case connect(ana_config:db()) of
        {ok, C} ->
            ok = epgsql:close(C);
        {error, Reason} ->
            case erlang:monotonic_time(millisecond) + Wait > Deadline of
                true -> {error, Reason};
                false ->
                    logger:warning("database unavailable (~0p); retrying in ~b ms", [Reason, Wait]),
                    timer:sleep(Wait),
                    wait_for_database(min(Wait * 2, 8000), Deadline)
            end
    end.

%% RF-023-05: ANA_DB_HOST may list several addresses ("pg1,pg2"). With more
%% than one, only the primary is accepted (pg_is_in_recovery() = false), so a
%% promoted replica is found after a failover; the last address that worked
%% is tried first. Mode `any` accepts replicas (read-only use).
-spec connect(map()) -> {ok, pid()} | {error, term()}.
connect(Config) -> connect(Config, primary).

-spec connect(map(), primary | any) -> {ok, pid()} | {error, term()}.
connect(Config = #{host := Host}, Mode) ->
    case hosts(Host) of
        [Single] -> safe_connect(Config#{host => Single});
        Hosts -> try_hosts(prefer(Hosts), Config, Mode, no_hosts)
    end.

%% A failed epgsql:connect stops the connection process with the error as exit
%% reason, and the caller is linked to it: a caller that does not trap exits (an
%% HTTP request, for instance) would die instead of getting {error, Reason}.
safe_connect(Config) ->
    case process_flag(trap_exit, true) of
        true -> normalize(catch epgsql:connect(Config));          % already trapping (pools)
        false ->
            R = normalize(catch epgsql:connect(Config)),
            flush_exits(),
            process_flag(trap_exit, false),
            R
    end.

normalize({ok, C}) -> {ok, C};
normalize({error, R}) -> {error, R};
normalize({'EXIT', R}) -> {error, R};
normalize(Other) -> {error, Other}.

flush_exits() ->
    receive {'EXIT', _, _} -> flush_exits()
    after 0 -> ok
    end.

%% Read-only connections (SQL console): replicas first with a short connect
%% timeout; then the primary the pools are using (no new probing), then any.
-spec connect_read(map(), string()) -> {ok, pid()} | {error, term()}.
connect_read(Config, Replicas) ->
    Fast = Config#{timeout => 3000},
    case Replicas =/= "" andalso first_ok(hosts(Replicas), Fast, no_hosts) of
        {ok, C} -> {ok, C};
        _ ->
            Primary = persistent_term:get({?MODULE, last_primary}, undefined),
            All = hosts(maps:get(host, Config)),
            Order = case lists:member(Primary, All) of
                true -> [Primary | lists:delete(Primary, All)];
                false -> All
            end,
            first_ok(Order -- hosts(Replicas), Config, no_hosts)
    end.

-spec hosts(string()) -> [string()].
hosts(Host) ->
    [H || H0 <- string:split(Host, ",", all), H <- [string:trim(H0)], H =/= ""].

prefer(Hosts) ->
    Last = persistent_term:get({?MODULE, last_primary}, undefined),
    case lists:member(Last, Hosts) of
        true -> [Last | lists:delete(Last, Hosts)];
        false -> Hosts
    end.

%% Every address is probed; among the primaries the one with the newest WAL
%% timeline wins. A promoted replica always has a newer timeline than the old
%% primary, so an old primary that comes back without being demoted (split
%% brain) is never chosen — not even after the core restarts (CA T-023-09).
try_hosts(Hosts, Config, any, _) ->
    first_ok(Hosts, Config, no_hosts);
try_hosts(Hosts, Config, primary, _) ->
    %% An address that failed in the last 15 s is skipped (unless all did), so a dead
    %% host costs one connect timeout per window, not one per connection.
    Now = erlang:monotonic_time(millisecond),
    {Alive, Skipped} = lists:partition(fun(H) -> Now - persistent_term:get({?MODULE, down, H}, -100000) > 15000 end, Hosts),
    First = [{H, probe(H, Config)} || H <- Alive],
    %% No primary among the "alive" ones: the skipped addresses get their chance right away
    %% (a replica that was down a moment ago may be the new primary).
    Probes = case [x || {_, {primary, _, _}} <- First] of
        [] -> First ++ [{H, probe(H, Config)} || H <- Skipped];
        _ -> First
    end,
    _ = [persistent_term:put({?MODULE, down, H}, Now) || {H, {error, _}} <- Probes],
    _ = [persistent_term:erase({?MODULE, down, H}) || {H, {primary, _, _}} <- Probes],
    Primaries = [{TL, H, C} || {H, {primary, TL, C}} <- Probes],
    Last = case [R || {_, {error, R}} <- Probes] ++ [{not_primary, H} || {H, replica} <- Probes] of
        [] -> no_hosts;
        [R | _] -> R
    end,
    case lists:reverse(lists:keysort(1, Primaries)) of
        [] -> {error, Last};
        [{TL, H, C} | Others] ->
            _ = [catch epgsql:close(O) || {_, _, O} <- Others],
            _ = Others =/= [] andalso ok =:= logger:warning(
                  "more than one primary answered (~p); using ~s (timeline ~b)", [[X || {_, X, _} <- Primaries], H, TL]),
            persistent_term:put({?MODULE, last_primary}, H),
            {ok, C}
    end.

first_ok([], _, Last) -> {error, Last};
first_ok([H | Rest], Config, _) ->
    case safe_connect(Config#{host => H}) of
        {ok, C} -> {ok, C};
        {error, Reason} -> first_ok(Rest, Config, {H, Reason})
    end.

probe(H, Config) ->
    %% A host going down (or shutting down) must not hold the switch-over: 3 s at most per address.
    case safe_connect(Config#{host => H, timeout => min(maps:get(timeout, Config, 5000), 3000)}) of
        {ok, C} ->
            case epgsql:squery(C, "SELECT pg_is_in_recovery(), CASE WHEN pg_is_in_recovery() THEN 0 ELSE "
                                  "('x' || substring(pg_walfile_name(pg_current_wal_lsn()) from 1 for 8))::bit(32)::int END") of
                {ok, _, [{<<"f">>, TL}]} -> {primary, binary_to_integer(TL), C};
                _ -> catch epgsql:close(C), replica
            end;
        {error, Reason} -> {error, {H, Reason}}
    end.

%% Runs Fun(Conn) with a connection borrowed from the pool.
-spec with_connection(fun((pid()) -> T)) -> T | {error, map()}.
with_connection(Fun) -> with_connection(?MODULE, Fun, ?CHECKOUT_TIMEOUT).

with_connection(Pool, Fun, Timeout) ->
    case checkout(Pool, Timeout) of
        {ok, C} ->
            try Fun(C)
            after checkin(Pool, C)
            end;
        {error, _} = E -> E
    end.

%% Generic transaction for internal core code.
-spec transaction(fun((pid()) -> {ok, T} | {error, term()})) -> {ok, T} | {error, term()}.
transaction(Fun) ->
    with_connection(fun(C) ->
        {ok, [], []} = epgsql:squery(C, "BEGIN"),
        try Fun(C) of
            {ok, _} = Ok ->
                Bulk = bulk_tables(C),
                case epgsql:squery(C, "COMMIT") of
                    {ok, [], []} -> analyze_later(Bulk), Ok;
                    {error, E} -> {error, sql_error(E)}
                end;
            Other ->
                _ = epgsql:squery(C, "ROLLBACK"),
                Other
        catch Class:Reason:Stack ->
            _ = epgsql:squery(C, "ROLLBACK"),
            erlang:raise(Class, Reason, Stack)
        end
    end).

%% Parameterized query. Returns a compact, JSON-ready shape:
%%   {ok, #{columns => [#{name, type}], rows => [[V]], affected => N}}
-spec query(pid(), iodata(), [term()]) -> {ok, map()} | {error, map()}.
query(C, Sql, Params) ->
    mark_volume(C, Sql),
    case prepare(C, Sql) of
        {ok, #statement{types = Types} = St0} ->
            [Params1] = local_times(C, Types, [Params]),
            St = still_prepared(C, Sql, St0),
            case ana_types:coerce_params(Types, Params1) of
                {ok, Values} ->
                    Raw = epgsql:prepared_query(C, St, Values),
                    case replan_after(C, Raw) of
                        ok -> result(Raw);
                        {error, _} = E -> E
                    end;
                {error, Msg} -> {error, #{code => <<"SQL_PARAMETER">>, message => Msg}}
            end;
        {error, _} = E -> E
    end.

%% Issue #57: a date and time without an offset given for a timestamptz is a time of the installation's zone, as
%% PostgreSQL itself reads it ('2026-12-04T17:34'::timestamptz) — Python programs run on that zone and the Studio
%% pickers send it so. The binary protocol would take it as UTC (3 h off in Brazil): those values, and only those,
%% are converted by the database on the same connection, in one round trip, with the zone's own rules (summer time).
%% Values that do not parse stay as they are, so the usual type error tells the program.
local_times(C, Types, ParamLists) ->
    Naive = lists:usort([V || Ps <- ParamLists, length(Ps) =:= length(Types),
                              {T, P} <- lists:zip(Types, Ps), V <- naive_values(T, P)]),
    case Naive of
        [] -> ParamLists;
        _ ->
            Sql = "SELECT v, to_char((v::timestamp AT TIME ZONE $2) AT TIME ZONE 'UTC', "
                  "'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') AS t FROM unnest($1::text[]) AS v",
            {ok, St} = prepare(C, Sql),
            case epgsql:prepared_query(C, St, [Naive, list_to_binary(ana_config:timezone())]) of
                {ok, _, Rows} ->
                    M = maps:from_list(Rows),
                    [case length(Ps) =:= length(Types) of
                         true -> lists:zipwith(fun(T, P) -> to_utc(T, P, M) end, Types, Ps);
                         false -> Ps
                     end || Ps <- ParamLists];
                _ -> ParamLists
            end
    end.

naive_values(timestamptz, V) when is_binary(V) ->
    [V || ana_types:naive_timestamp(V)];
naive_values({array, timestamptz}, L) when is_list(L) ->
    [V || V <- L, is_binary(V), ana_types:naive_timestamp(V)];
naive_values(_, _) -> [].

to_utc(timestamptz, V, M) when is_binary(V) -> maps:get(V, M, V);
to_utc({array, timestamptz}, L, M) when is_list(L) -> [case is_binary(V) of true -> maps:get(V, M, V); false -> V end || V <- L];
to_utc(_, P, _) -> P.

%% Same statement with many parameter lists, in a single round trip.
-spec batch(pid(), iodata(), [[term()]]) -> {ok, map()} | {error, map()}.
batch(C, Sql, Batch) ->
    mark_volume(C, Sql),
    case prepare(C, Sql) of
        {ok, #statement{types = Types} = St0} ->
            Coerced = [ana_types:coerce_params(Types, P) || P <- local_times(C, Types, Batch)],
            St = still_prepared(C, Sql, St0),
            case [M || {error, M} <- Coerced] of
                [Msg | _] -> {error, #{code => <<"SQL_PARAMETER">>, message => Msg}};
                [] ->
                    {_Cols, Resps} = epgsql:execute_batch(C, St, [V || {ok, V} <- Coerced]),
                    case sum_batch(Resps, 0) of
                        {ok, _} = Sum ->
                            %% Only the rows written count (a batch of reads grows no table).
                            Written = lists:sum([N || R <- Resps, N <- written_rows(R)]),
                            case replan_after(C, {ok, Written}) of
                                ok -> Sum;
                                {error, _} = E -> E
                            end;
                        Err -> Err
                    end
            end;
        {error, _} = E -> E
    end.

%% Ad hoc query, no cache, reading at most Max rows from the server (portal
%% with a limit: huge results are never materialized). SQL console.
-spec query_limited(pid(), binary(), pos_integer()) -> {ok, map()} | {error, map()}.
query_limited(C, Sql, Max) ->
    case epgsql:parse(C, "", Sql, []) of
        {ok, #statement{types = [], columns = Cols} = St} ->
            case epgsql:bind(C, St, "", []) of
                ok ->
                    R = epgsql:execute(C, St, "", Max + 1),
                    _ = epgsql:sync(C),
                    case R of
                        {partial, Rows} ->
                            {ok, (compact(Cols, lists:sublist(Rows, Max), Max))#{truncated => true}};
                        {ok, Rows} when is_list(Rows) ->
                            {ok, (compact(Cols, Rows, length(Rows)))#{truncated => false}};
                        {ok, N} when is_integer(N) ->
                            {ok, #{columns => [], rows => [], affected => N, truncated => false}};
                        {ok, N, Rows} ->
                            {ok, (compact(Cols, Rows, N))#{truncated => false}};
                        {error, E} -> {error, sql_error(E)}
                    end;
                {error, E} -> {error, sql_error(E)}
            end;
        {ok, _} ->
            {error, #{code => <<"SQL_PARAMETER">>,
                      message => <<"parâmetros não são suportados no console"/utf8>>}};
        {error, E} -> {error, sql_error(E)}
    end.

squery(C, Sql) ->
    case epgsql:squery(C, Sql) of
        {error, E} -> {error, sql_error(E)};
        R -> R
    end.

%% Conveniences for core code: rows as maps with binary keys.
-spec rows(iodata(), [term()]) -> {ok, [map()]} | {error, map()}.
rows(Sql, Params) ->
    with_connection(fun(C) ->
        case query(C, Sql, Params) of
            {ok, R} -> {ok, as_maps(R)};
            E -> E
        end
    end).

%% The same inside a transaction (spec 039: the BPM engine moves a case under its lock).
-spec rows(pid(), iodata(), [term()]) -> {ok, [map()]} | {error, map()}.
rows(C, Sql, Params) ->
    case query(C, Sql, Params) of
        {ok, R} -> {ok, as_maps(R)};
        E -> E
    end.

-spec one(iodata(), [term()]) -> {ok, map() | undefined} | {error, map()}.
one(Sql, Params) ->
    case rows(Sql, Params) of
        {ok, [R | _]} -> {ok, R};
        {ok, []} -> {ok, undefined};
        E -> E
    end.

-spec exec(iodata(), [term()]) -> {ok, non_neg_integer()} | {error, map()}.
exec(Sql, Params) ->
    with_connection(fun(C) ->
        case query(C, Sql, Params) of
            {ok, #{affected := N}} -> {ok, N};
            E -> E
        end
    end).

status(Pool) -> gen_server:call(Pool, status).

%% ==========================================================================
%% Checkout / checkin
%% ==========================================================================

-spec checkout(atom(), timeout()) -> {ok, pid()} | {error, map()}.
checkout(Pool, Timeout) ->
    Ref = make_ref(),
    try gen_server:call(Pool, {checkout, self(), Ref}, Timeout)
    catch exit:{timeout, _} ->
        %% Give up; if the connection was lent meanwhile, the pool takes it back.
        gen_server:cast(Pool, {give_up, self(), Ref}),
        {error, #{code => <<"OVERLOAD">>,
                  message => <<"nenhuma conexão de banco disponível"/utf8>>}}
    end.

checkin(Pool, C) ->
    gen_server:cast(Pool, {checkin, C, self()}).

%% ==========================================================================
%% gen_server
%% ==========================================================================

init({Name, Config, Size}) ->
    process_flag(trap_exit, true),
    _ = case ets:whereis(?CACHE) of
        undefined -> ets:new(?CACHE, [named_table, public, set, {read_concurrency, true}]);
        _ -> ok
    end,
    {ok, open_up_to(#st{name = Name, config = Config, size = max(1, Size)})}.

handle_call({checkout, Client, Ref}, _From, St = #st{free = [C | Rest]}) ->
    {reply, {ok, C}, lend(C, Client, Ref, St#st{free = Rest})};
handle_call({checkout, _, _}, _From, St = #st{free = [], open = 0, refill = T}) when T =/= undefined ->
    %% CA-023-02: database down and no connection left — fail fast, don't queue.
    {reply, {error, #{code => <<"DB_UNAVAILABLE">>,
                      message => <<"banco de dados indisponível; tente novamente em instantes"/utf8>>}}, St};
handle_call({checkout, Client, Ref}, From, St = #st{queue = Q}) ->
    {noreply, open_up_to(St#st{queue = queue:in({From, Client, Ref}, Q)})};
handle_call(status, _From, St) ->
    {reply, #{free => length(St#st.free), busy => maps:size(St#st.busy),
              waiting => queue:len(St#st.queue), size => St#st.size}, St}.

handle_cast({checkin, C, Client}, St) ->
    case find(C, Client, St#st.busy) of
        {Mon, _} ->
            demonitor(Mon, [flush]),
            {noreply, release(C, St#st{busy = maps:remove(Mon, St#st.busy)})};
        none ->
            {noreply, St}
    end;
handle_cast({give_up, Client, Ref}, St = #st{queue = Q, busy = Busy}) ->
    Q2 = queue:filter(fun({_, Cl, R}) -> not (Cl =:= Client andalso R =:= Ref) end, Q),
    Late = [{Mon, C} || Mon := {C, Cl, R} <- Busy, Cl =:= Client, R =:= Ref],
    St2 = lists:foldl(fun({Mon, C}, S) ->
                          demonitor(Mon, [flush]),
                          release(C, S#st{busy = maps:remove(Mon, S#st.busy)})
                      end, St#st{queue = Q2}, Late),
    {noreply, St2};
handle_cast({clean, C}, St) ->
    {noreply, release(C, St)};
handle_cast({discard, C}, St) ->
    discard(C),
    {noreply, open_up_to(St#st{open = St#st.open - 1})}.

handle_info({'DOWN', Mon, process, _Client, _}, St) ->
    case maps:take(Mon, St#st.busy) of
        {{C, _, _}, Busy} ->
            %% RNF-001-08: clean outside the pool process (may take a while).
            Pool = self(),
            spawn(fun() -> clean(Pool, C) end),
            {noreply, St#st{busy = Busy}};
        error ->
            {noreply, St}
    end;
handle_info({'EXIT', C, Reason}, St) ->
    Free = lists:delete(C, St#st.free),
    Busy = maps:filter(fun(_, {Cx, _, _}) -> Cx =/= C end, St#st.busy),
    Ours = length(Free) =/= length(St#st.free) orelse maps:size(Busy) =/= maps:size(St#st.busy),
    case Ours of
        true ->
            %% A pool connection died (database restart, network...): replace it.
            logger:warning("pool ~s: connection closed: ~0p", [St#st.name, Reason]),
            clear_cache(C),
            {noreply, schedule_refill(St#st{free = Free, busy = Busy, open = St#st.open - 1})};
        false ->
            %% Helper process (e.g. a failed connection attempt): ignore.
            {noreply, St}
    end;
handle_info(refill, St) ->
    {noreply, open_up_to(St#st{refill = undefined})};
handle_info(_, St) ->
    {noreply, St}.

terminate(_, St) ->
    _ = [catch epgsql:close(C) || C <- St#st.free],
    ok.

%% ==========================================================================
%% Pool internals
%% ==========================================================================

lend(C, Client, Ref, St) ->
    Mon = monitor(process, Client),
    St#st{busy = (St#st.busy)#{Mon => {C, Client, Ref}}}.

find(C, Client, Busy) ->
    maps:fold(fun(Mon, {Cx, Cl, _}, none) when Cx =:= C, Cl =:= Client -> {Mon, C};
                 (_, _, Acc) -> Acc
              end, none, Busy).

%% Hands the connection to the next waiter (if still alive) or keeps it.
release(C, St = #st{queue = Q}) ->
    ets:delete(?CACHE, {C, '$written'}),            % L-030: rows are counted per loan, not forever
    ets:delete(?CACHE, {C, '$bulk'}),
    ets:delete(?CACHE, {C, '$grew'}),
    case queue:out(Q) of
        {{value, {From, Client, Ref}}, Q2} ->
            case is_process_alive(Client) of
                true ->
                    gen_server:reply(From, {ok, C}),
                    lend(C, Client, Ref, St#st{queue = Q2});
                false ->
                    release(C, St#st{queue = Q2})
            end;
        {empty, _} ->
            St#st{free = [C | St#st.free]}
    end.

clean(Pool, C) ->
    Ok = try
        {ok, [], []} = epgsql:squery(C, "ROLLBACK"),
        {ok, [], []} = epgsql:squery(C, "RESET ALL"),
        true
    catch _:_ -> false
    end,
    case Ok of
        true -> gen_server:cast(Pool, {clean, C});
        false -> gen_server:cast(Pool, {discard, C})
    end.

discard(C) ->
    clear_cache(C),
    unlink(C),
    catch epgsql:close(C).

open_up_to(St = #st{open = O, size = S}) when O >= S -> St#st{backoff = 250};
open_up_to(St = #st{open = O, config = Config, name = Name}) ->
    case connect(Config()) of
        {ok, C} ->
            open_up_to(release(C, St#st{open = O + 1}));
        {error, Reason} ->
            logger:error("pool ~s: cannot open connection (retry in ~b ms): ~0p",
                         [Name, St#st.backoff, Reason]),
            schedule_refill(St)
    end.

%% A single pending timer, exponential backoff up to 2 s (RNF-023-02: the core is back within seconds
%% after the database returns or a replica is promoted; a longer pause only delays the recovery).
schedule_refill(St = #st{refill = undefined, backoff = B}) ->
    St#st{refill = erlang:send_after(B, self(), refill), backoff = min(B * 2, 2000)};
schedule_refill(St) ->
    St.

%% ==========================================================================
%% Prepared statements (RNF-001-09)
%% ==========================================================================

prepare(C, Sql0) ->
    Sql = iolist_to_binary(Sql0),
    case ets:lookup(?CACHE, {C, Sql}) of
        [{_, St}] -> {ok, St};
        [] ->
            limit_cache(C),
            Name = "ana_" ++ integer_to_list(erlang:unique_integer([positive])),
            case epgsql:parse(C, Name, Sql, []) of
                {ok, St} ->
                    ets:insert(?CACHE, {{C, Sql}, St}),
                    _ = ets:update_counter(?CACHE, {C, '$n'}, 1, {{C, '$n'}, 0}),
                    {ok, St};
                {error, E} ->
                    {error, sql_error(E)}
            end
    end.

%% L-030: PostgreSQL keeps, per connection, the plans it made — the reference checks of the foreign keys included.
%% A plan made while a table was small reads the whole table; after writes that grow it by thousands of rows (an
%% import), every reference check of the next statement would scan it again: quadratic, minutes
%% instead of seconds, depending on whether autovacuum happened to analyze the table before. After every 5 000 rows
%% written the plans of the connection are dropped and made again for the table's present size (the same as ana_datacopy).
replan_after(C, {ok, N, _Cols, _Rows}) when is_integer(N) -> written(C, N);
replan_after(C, {ok, N}) when is_integer(N) -> written(C, N);
replan_after(_, _) -> ok.

written_rows({ok, N}) when is_integer(N) -> [N];
written_rows({ok, N, _}) when is_integer(N) -> [N];
written_rows(_) -> [].

%% Rows written during one loan of the connection (a request, a run, a job), kept with the connection (the statement
%% cache) so that every process using the loan adds to it; it goes back to 0 when the connection returns to the pool.
%% Only a loan that writes in volume drops the plans. Counting them forever would drop the plans of every
%% connection now and then, in the middle of ordinary work (the integration queue's p95 went from 15 to 50 ms in the
%% baseline of PR #67). The counter goes back to 0 when it passes the limit, atomically; 0 after an increment says
%% it did. Writes spread over many loans are not "slow" by nature (L-104: imports of 100 lines one after the other
%% grew a table tenfold inside autovacuum's interval): a loan that wrote ?GROWTH_ROWS rows is marked, and its commit
%% looks at how much its tables grew (bulk_tables/1).
written(_, 0) -> ok;
written(C, N) ->
    Key = {C, '$written'},
    case ets:update_counter(?CACHE, Key, {2, N, ?REPLAN_ROWS - 1, 0}, {Key, 0}) of
        0 -> ets:insert(?CACHE, {{C, '$bulk'}, true}), discard_plans(C);
        W when W >= ?GROWTH_ROWS -> ets:insert(?CACHE, {{C, '$grew'}, true}), ok;
        _ -> ok
    end.

%% Spec 083 (D8, RF-083-07): DISCARD PLANS renews the plans of this connection only; the other connections of the
%% pools keep plans made while the tables were small until autovacuum analyzes them. So a transaction that wrote in
%% volume (the counter above passed the limit in this loan) has its tables analyzed right after its commit. Before
%% the commit it reads, from the transaction's own statistics, the tables it changed by at least the same limit —
%% one cheap read, only in the loans that wrote in volume. A transaction undone analyzes nothing.
%%
%% L-104: a plan is made again only when the planner's picture of the table changes (an analysis, a vacuum). So a
%% connection that still keeps a plan made for a small table — a reference check that reads the whole table — means
%% the planner still believes the table is small: its file has grown past the pages the last analysis saw. A loan
%% that wrote ?GROWTH_ROWS rows has analyzed, after its commit, every table it inserted into whose file has doubled
%% since (at least 4 pages more): the stale plans of every connection go, and a table is never more than twice what
%% the planner thinks. Same rule as ana_datacopy (replan when the table doubles), now across loans. The analysis runs
%% after the commit, out of the response's way, so the next call may start before it ends: this connection — the one
%% the pool most likely lends next — drops its own plans at once (DISCARD PLANS, before the commit: it writes nothing;
%% should it fail, the commit reports it), and the planner, with the file's present size, makes them right again.
-spec bulk_tables(pid()) -> [binary()].
bulk_tables(C) ->
    Bulk = ets:member(?CACHE, {C, '$bulk'}),
    case Bulk orelse ets:member(?CACHE, {C, '$grew'}) of
        false -> [];
        true ->
            Sql = ["SELECT format('%I.%I', s.schemaname, s.relname) FROM pg_stat_xact_user_tables s "
                   "JOIN pg_class c ON c.oid = s.relid WHERE ", growth_sql(),
                   [[" OR s.n_tup_ins + s.n_tup_upd + s.n_tup_del >= ", integer_to_list(?REPLAN_ROWS)] || Bulk],
                   " ORDER BY 1"],
            case epgsql:squery(C, Sql) of
                {ok, _, []} -> [];
                {ok, _, Rows} -> _ = discard_plans(C), [T || {T} <- Rows];
                _ -> []
            end
    end.

%% Spec 083 (D9, RF-083-08): a function that writes thousands of rows in one call (SELECT carbon.refresh()) is one
%% row for the counter above. The functions that do so are listed in priv/bulk_writing_functions.json ("volume");
%% a statement that calls one marks the loan, and the commit reads from the database itself how many rows each table
%% had (bulk_tables/1) — the exact count, with no change in the function. One match of a precompiled pattern per
%% statement; a file missing or without volume functions matches nothing.
mark_volume(C, Sql) ->
    case calls_volume(Sql, volume()) of
        true -> ets:insert(?CACHE, {{C, '$bulk'}, true}), ok;
        false -> ok
    end.

-spec calls_volume(iodata(), none | binary:cp()) -> boolean().
calls_volume(_, none) -> false;
calls_volume(Sql, Pattern) -> binary:match(iolist_to_binary(Sql), Pattern) =/= nomatch.

%% The tables this transaction inserted into whose file holds twice the pages the planner last saw (4 at least).
-spec growth_sql() -> iolist().
growth_sql() ->
    "(s.n_tup_ins > 0 AND pg_relation_size(s.relid) >= 8192::bigint * greatest(2 * c.relpages, c.relpages + 4))".

%% The call is the name followed by "(": a table with a longer name (carbon.refresh_state) is not the function.
-spec volume_pattern([binary()]) -> none | binary:cp().
volume_pattern([]) -> none;
volume_pattern(Names) -> binary:compile_pattern([<<N/binary, "(">> || N <- Names]).

volume() ->
    case persistent_term:get({?MODULE, volume}, undefined) of
        undefined ->
            %% Read once; a list missing or unreadable marks nothing (the autovacuum still analyzes, later).
            P = try
                {ok, B} = file:read_file(filename:join(code:priv_dir(ana), "bulk_writing_functions.json")),
                #{<<"functions">> := Fs} = json:decode(B),
                volume_pattern([N || {N, #{<<"kind">> := <<"volume">>}} <- maps:to_list(Fs)])
            catch _:Why ->
                logger:warning("priv/bulk_writing_functions.json ilegível; nenhuma função marcada como volume: ~0p", [Why]),
                none
            end,
            persistent_term:put({?MODULE, volume}, P),
            P;
        P -> P
    end.

%% After the commit, out of the response's way: ANALYZE renews the statistics and invalidates the plans of every
%% connection. It blocks no reading or writing — only another analysis or an index being made on the same table. One
%% table at a time, with its own time limit; what it cost goes to the technical log (and, measured, to the writing
%% budget of spec 063, P15). A failure is logged, never raised: the next autovacuum does the same work later.
-spec analyze_later([binary()]) -> ok.
analyze_later([]) -> ok;
analyze_later(Tables) ->
    _ = spawn(fun() -> analyze(Tables) end),
    ok.

analyze(Tables) ->
    _ = with_connection(fun(C) ->
        _ = epgsql:squery(C, ["SET statement_timeout = ", integer_to_list(?ANALYZE_TIMEOUT_MS)]),
        lists:foreach(fun(T) -> analyze_one(C, T) end, Tables),
        _ = epgsql:squery(C, "RESET statement_timeout")
    end),
    ok.

analyze_one(C, Table) ->
    T0 = erlang:monotonic_time(millisecond),
    Lsn = case epgsql:squery(C, "SELECT pg_current_wal_lsn()::text") of
        {ok, _, [{L}]} -> L;
        _ -> undefined
    end,
    case epgsql:squery(C, ["ANALYZE ", Table]) of
        {ok, [], []} ->
            Wal = case Lsn =/= undefined andalso
                       epgsql:squery(C, ["SELECT pg_wal_lsn_diff(pg_current_wal_lsn(), '", Lsn, "')::bigint"]) of
                {ok, _, [{W}]} -> W;
                _ -> <<"?">>
            end,
            logger:notice("ANALYZE ~s após gravação em volume: ~b ms, ~s B de WAL no período (spec 083, D8)",
                          [Table, erlang:monotonic_time(millisecond) - T0, Wal]);
        {error, E} ->
            logger:warning("ANALYZE ~s após gravação em volume falhou (o autovacuum fará depois): ~0p", [Table, E])
    end.

%% DISCARD PLANS writes nothing and practically never fails; if it does (the statement was cancelled, the time limit
%% ran out), the transaction is already aborted: the write is reported with that error, not as done, so the next
%% statement does not fail with a puzzling "current transaction is aborted".
discard_plans(C) ->
    case epgsql:squery(C, "DISCARD PLANS") of
        {error, E} -> {error, sql_error(E)};
        _ -> ok
    end.

%% L-029: preparing another statement (the zone conversion of local_times) may reach the cache limit and run
%% DEALLOCATE ALL, which drops the statement prepared just before it on the server. The statement is taken again from
%% the cache — the same one when nothing was dropped (one ETS lookup), parsed again when it was.
still_prepared(C, Sql, St) ->
    case ets:lookup(?CACHE, {C, iolist_to_binary(Sql)}) of
        [{_, St}] -> St;
        _ ->
            {ok, St1} = prepare(C, Sql),
            St1
    end.

limit_cache(C) ->
    case ets:lookup(?CACHE, {C, '$n'}) of
        [{_, N}] when N >= ?CACHE_MAX_PER_CONNECTION ->
            %% Avoids unbounded growth on the server with dynamic SQL.
            _ = epgsql:squery(C, "DEALLOCATE ALL"),
            clear_cache(C);
        _ -> ok
    end.

clear_cache(C) ->
    ets:match_delete(?CACHE, {{C, '_'}, '_'}).

%% ==========================================================================
%% Results
%% ==========================================================================

result({ok, Cols, Rows}) -> {ok, compact(Cols, Rows, length(Rows))};
result({ok, N, Cols, Rows}) -> {ok, compact(Cols, Rows, N)};
result({ok, N}) when is_integer(N) -> {ok, #{columns => [], rows => [], affected => N}};
result({error, E}) -> {error, sql_error(E)}.

compact(Cols, Rows, N) ->
    Types = [T || #column{type = T} <- Cols],
    #{columns => [#{name => Name, type => ana_types:type_name(T)}
                  || #column{name = Name, type = T} <- Cols],
      rows => [lists:zipwith(fun ana_types:to_json/2, tuple_to_list(R), Types) || R <- Rows],
      affected => N}.

sum_batch([], Total) -> {ok, #{columns => [], rows => [], affected => Total}};
sum_batch([{ok, N} | R], T) when is_integer(N) -> sum_batch(R, T + N);
sum_batch([{ok, N, _} | R], T) when is_integer(N) -> sum_batch(R, T + N);
sum_batch([{ok, Rows} | R], T) when is_list(Rows) -> sum_batch(R, T + length(Rows));
sum_batch([{error, E} | _], _) -> {error, sql_error(E)}.

as_maps(#{columns := Cols, rows := Rows}) ->
    Names = [N || #{name := N} <- Cols],
    [maps:from_list(lists:zip(Names, R)) || R <- Rows].

sql_error(#error{code = <<"25006">>}) ->
    case {catch ana_mode:read_only(), ana_license:restricted()} of
        {true, _} ->
            %% Spec 077 (D14): the installation's read-only mode — the message says why and until when.
            #{code => <<"READ_ONLY_MODE">>, sqlstate => <<"25006">>, message => ana_mode:message()};
        {_, true} ->
            %% Spec 009 (RF-009-05): the license's restricted mode opens read-only execution transactions.
            #{code => <<"LICENSE_RESTRICTED">>, sqlstate => <<"25006">>,
              message => <<"licença vencida ou inválida: o ERP está somente para consulta (peça ao administrador para instalar a licença)"/utf8>>};
        _ ->
            %% Spec 020 (RF-020-13): so does a simulation.
            #{code => <<"SIMULATION_READ_ONLY">>, sqlstate => <<"25006">>,
              message => <<"simulação não grava nada: o programa tentou gravar durante a simulação"/utf8>>}
    end;
sql_error(#error{code = <<"42501">>, message = <<"new row violates row-level security", _/binary>>}) ->
    %% Spec 009 (D10): writing a document outside the user's data scope.
    #{code => <<"DATA_SCOPE">>, sqlstate => <<"42501">>,
      message => <<"o registro fica fora dos dados que você pode ver (centro de custo, carteira ou projetos)"/utf8>>};
sql_error(#error{code = Code, message = Msg, extra = Extra}) ->
    Base = #{code => <<"SQL">>, sqlstate => Code, message => Msg},
    case proplists:get_value(detail, Extra) of
        undefined -> Base;
        D -> Base#{detail => D}
    end;
sql_error(Other) ->
    #{code => <<"SQL">>, message => unicode:characters_to_binary(io_lib:format("~0p", [Other]))}.
