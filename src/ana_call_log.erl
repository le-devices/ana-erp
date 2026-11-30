%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Connector call log (spec 017, RF-017-09), batched (spec 062, T-062-11, D7; spec 063, P15).
%%
%% Each connector call used to write its own row from a process spawned for it: one commit — and one WAL flush —
%% per call, and as many processes waiting for the database as calls in a burst. Calls are now buffered here and
%% written together every second (or every 500 calls), through a bounded mailbox: under a burst beyond the limit
%% the record is dropped and counted (ana_bounded), never the call. The connectors screen flushes first, so it
%% always shows the calls already made on this node.
-module(ana_call_log).
-behaviour(gen_server).

-export([start_link/0, record/1, flush/0]).
-export([init/1, handle_call/3, handle_cast/2, handle_info/2, terminate/2]).

-define(FLUSH_MS, 1000).
-define(BATCH, 500).
-define(MAX_QUEUE, 50000).

start_link() -> gen_server:start_link({local, ?MODULE}, ?MODULE, [], []).

%% #{connector, method, path, status, ms, error, execution_id}
-spec record(map()) -> ok.
record(Entry) -> ana_bounded:cast(?MODULE, {record, Entry#{at => erlang:system_time(microsecond)}}, ?MAX_QUEUE).

%% Writes what is buffered now (the screen reads right after).
-spec flush() -> ok.
flush() ->
    case whereis(?MODULE) of
        undefined -> ok;
        _ -> catch gen_server:call(?MODULE, flush, 10000), ok
    end.

init([]) ->
    process_flag(trap_exit, true),
    erlang:send_after(?FLUSH_MS, self(), flush),
    {ok, #{buffer => [], n => 0}}.

handle_call(flush, _From, S) -> {reply, ok, write(S)};
handle_call(_, _, S) -> {reply, {error, unknown}, S}.

handle_cast({record, E}, S = #{buffer := B, n := N}) when N + 1 >= ?BATCH -> {noreply, write(S#{buffer := [E | B], n := N + 1})};
handle_cast({record, E}, S = #{buffer := B, n := N}) -> {noreply, S#{buffer := [E | B], n := N + 1}};
handle_cast(_, S) -> {noreply, S}.

handle_info(flush, S) ->
    erlang:send_after(?FLUSH_MS, self(), flush),
    {noreply, write(S)};
handle_info(_, S) -> {noreply, S}.

terminate(_, S) -> _ = write(S), ok.

write(S = #{buffer := []}) -> S;
write(S = #{buffer := B}) ->
    Col = fun(K) -> [maps:get(K, E, null) || E <- lists:reverse(B)] end,
    At = [calendar:system_time_to_rfc3339(T, [{unit, microsecond}, {offset, "Z"}]) || T <- Col(at)],
    _ = catch ana_db:exec(
        "INSERT INTO integration.call_log (connector, method, path, status, ms, error, execution_id, at) "
        "SELECT * FROM unnest($1::text[], $2::text[], $3::text[], $4::int[], $5::int[], $6::text[], $7::text[]::uuid[], "
        "                     $8::text[]::timestamptz[])",
        [Col(connector), Col(method), Col(path), Col(status), Col(ms), Col(error), Col(execution_id),
         [list_to_binary(A) || A <- At]]),
    S#{buffer := [], n := 0}.
