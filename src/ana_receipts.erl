%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 080 (D4, RF-080-05): stopped receipts are identified again when a fact unblocks them — a customer registered
%% with the payer's document, a payer associated, a block released, a bill issued — never by a click on each line.
%%
%% The facts mark the receipts in the database (narrow triggers, migration 105) and wake topic "receipts" by NOTIFY
%% after the COMMIT (spec 062: events, not polling). On the leader, one worker at a time runs finance.identify_receipts
%% as the robot "system" (P14) until nothing is marked; what arrives meanwhile runs right after. A safety timer looks,
%% with one read and no write, for marks a lost notification left behind. Receipts are taken with SKIP LOCKED, so
%% a leader change never processes one twice.
-module(ana_receipts).
-behaviour(gen_server).
-export([start_link/0, pending/0, step/3]).
-export([init/1, handle_call/3, handle_cast/2, handle_info/2]).

-define(SAFETY_MS, 300000).
-define(ROUNDS, 20).            % 20 × 500 receipts per worker; with more, the server wakes itself again

-type state() :: #{worker := reference() | undefined, again := boolean()}.

start_link() -> gen_server:start_link({local, ?MODULE}, ?MODULE, [], []).

init([]) ->
    ok = ana_events:subscribe(<<"receipts">>),
    erlang:send_after(?SAFETY_MS, self(), safety),
    {ok, #{worker => undefined, again => false}}.

handle_call(_, _From, S) -> {reply, {error, unknown}, S}.
handle_cast(_, S) -> {noreply, S}.

handle_info({ana_event, <<"receipts">>, _}, S) -> {noreply, act(step(wake, S, #{leader => leader()}))};
handle_info(safety, S) ->
    erlang:send_after(?SAFETY_MS, self(), safety),
    Leader = leader(),
    {noreply, act(step(safety, S, #{leader => Leader, pending => Leader andalso pending()}))};
handle_info({'DOWN', Ref, process, _, _}, S = #{worker := Ref}) ->
    {noreply, act(step(done, S, #{leader => leader()}))};
handle_info(_, S) -> {noreply, S}.

%% The decision, without side effects (EUnit): one worker at a time; a wake during a run makes it run once more after;
%% the safety timer only starts one when a mark is pending; a follower never runs.
-spec step(wake | safety | done | next, state(), #{leader := boolean(), pending => boolean()}) -> {start | wait, state()}.
step(done, S, Facts) -> step(next, S#{worker := undefined}, Facts);
step(wake, S, Facts) -> step(next, S#{again := true}, Facts);
step(safety, S, Facts = #{pending := true}) -> step(wake, S, Facts);
step(safety, S, _) -> {wait, S};
step(next, S = #{worker := undefined, again := true}, #{leader := true}) -> {start, S#{again := false}};
step(next, S = #{worker := undefined}, #{leader := false}) -> {wait, S#{again := false}};
step(next, S, _) -> {wait, S}.

act({start, S}) ->
    {_, Ref} = spawn_monitor(fun() -> rounds(?ROUNDS) end),
    S#{worker := Ref};
act({wait, S}) -> S.

%% After ?ROUNDS batches with more to do (a large import), the worker ends and wakes the server again: the next batches
%% run right after, and a leader change in between is noticed.
rounds(0) -> ?MODULE ! {ana_event, <<"receipts">>, more}, ok;
rounds(N) ->
    case ana_execution:run(<<"finance.identify_receipts">>, #{}, ana_task:system_user(), #{origin => <<"internal">>}) of
        {ok, #{result := #{<<"more">> := true}}} -> rounds(N - 1);
        {ok, _} -> ok;
        {error, E} -> logger:warning("receipts: identification failed: ~0p", [E])
    end.

%% Marks left behind (one read through the partial index; nothing written).
-spec pending() -> boolean().
pending() ->
    case ana_db:one("SELECT EXISTS (SELECT 1 FROM finance.receipt WHERE recheck) AS p", []) of
        {ok, #{<<"p">> := true}} -> true;
        _ -> false
    end.

leader() ->
    case catch ana_scheduler:status() of
        #{leader := true} -> true;
        _ -> false
    end.
