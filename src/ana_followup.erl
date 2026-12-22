%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% A follow-up that the database asks for and a program does (specs 080 and 059; spec 062: events, not polling).
%%
%% A fact marks rows in the database and wakes a topic by NOTIFY after the COMMIT ("receipts": stopped receipts to
%% identify again; "fiscal": authorized notes to deliver). On the leader, one worker at a time runs the program as the
%% robot "system" (P14) until it answers that nothing more is left; what arrives meanwhile runs right after. A safety
%% timer looks, with one read and no write, for marks a lost notification left behind. The program takes its rows with
%% SKIP LOCKED, so a leader change never does one twice.
%%
%% One gen_server per follow-up, registered by its name, with its configuration:
%%   #{topic := binary(), program := binary(), pending := iodata() (SQL answering one boolean column "p"),
%%     rounds := pos_integer(), safety_ms := pos_integer()}.
-module(ana_followup).
-behaviour(gen_server).
-export([start_link/2, pending/1, step/3]).
-export([init/1, handle_call/3, handle_cast/2, handle_info/2]).

-type state() :: #{worker := reference() | undefined, again := boolean(), name => atom(), cfg => map()}.

-spec start_link(atom(), map()) -> {ok, pid()} | {error, term()}.
start_link(Name, Cfg) -> gen_server:start_link({local, Name}, ?MODULE, {Name, Cfg}, []).

init({Name, Cfg = #{topic := Topic, safety_ms := Ms}}) ->
    ok = ana_events:subscribe(Topic),
    erlang:send_after(Ms, self(), safety),
    {ok, #{worker => undefined, again => false, name => Name, cfg => Cfg}}.

handle_call(_, _From, S) -> {reply, {error, unknown}, S}.
handle_cast(_, S) -> {noreply, S}.

handle_info({ana_event, Topic, _}, S = #{cfg := #{topic := Topic}}) ->
    {noreply, act(step(wake, S, #{leader => leader()}))};
handle_info(safety, S = #{cfg := Cfg = #{safety_ms := Ms}}) ->
    erlang:send_after(Ms, self(), safety),
    Leader = leader(),
    {noreply, act(step(safety, S, #{leader => Leader, pending => Leader andalso pending(Cfg)}))};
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

act({start, S = #{name := Name, cfg := Cfg = #{rounds := N}}}) ->
    {_, Ref} = spawn_monitor(fun() -> rounds(Name, Cfg, N) end),
    S#{worker := Ref};
act({wait, S}) -> S.

%% After `rounds` batches with more to do (a large import), the worker ends and wakes the server again: the next batches
%% run right after, and a leader change in between is noticed.
rounds(Name, #{topic := Topic}, 0) -> Name ! {ana_event, Topic, more}, ok;
rounds(Name, Cfg = #{program := Program}, N) ->
    case ana_execution:run(Program, #{}, ana_task:system_user(), #{origin => <<"internal">>}) of
        {ok, #{result := #{<<"more">> := true}}} -> rounds(Name, Cfg, N - 1);
        {ok, _} -> ok;
        {error, E} -> logger:warning("~ts: ~ts failed: ~0p", [Name, Program, E])
    end.

%% Marks left behind (one read through a partial index; nothing written).
-spec pending(map()) -> boolean().
pending(#{pending := Sql}) ->
    case ana_db:one(Sql, []) of
        {ok, #{<<"p">> := true}} -> true;
        _ -> false
    end.

leader() ->
    case catch ana_scheduler:status() of
        #{leader := true} -> true;
        _ -> false
    end.
