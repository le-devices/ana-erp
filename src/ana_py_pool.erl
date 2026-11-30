%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Pool of prewarmed Python processes (RNF-002-07, P12).
%%
%% Keeps N processes that already loaded the runtime and sent "ready". Each one
%% is handed to a single execution (isolation) and replaced in the background.
%%
%% Spec 062 (T-062-10, P20): N follows the demand. A checkout that finds the pool empty (the run opens its own
%% process, ~30-80 ms) doubles the target up to ANA_PY_PREWARM_MAX; a period without any empty checkout halves
%% it back toward ANA_PY_PREWARM and closes the extra idle processes — memory stays bounded and comes back.
-module(ana_py_pool).
-behaviour(gen_server).

-export([start_link/0, checkout/0, status/0]).
-export([init/1, handle_call/3, handle_cast/2, handle_info/2, terminate/2]).

-define(SHRINK_MS, 30000).

-record(st, {
    target :: non_neg_integer(),
    base :: non_neg_integer(),
    max :: non_neg_integer(),
    empty = 0 :: non_neg_integer(),          % empty checkouts since the last shrink check
    empties = 0 :: non_neg_integer(),        % total, for the status
    ready = [] :: [{port(), integer()}],
    warming = 0 :: non_neg_integer()
}).

start_link() ->
    gen_server:start_link({local, ?MODULE}, ?MODULE, [], []).

-spec checkout() -> {ok, port(), integer()} | empty.
checkout() ->
    gen_server:call(?MODULE, {checkout, self()}, 5000).

status() ->
    gen_server:call(?MODULE, status).

init([]) ->
    process_flag(trap_exit, true),
    self() ! refill,
    Base = max(0, ana_config:integer("ANA_PY_PREWARM", 4)),
    erlang:send_after(?SHRINK_MS, self(), shrink),
    {ok, #st{target = Base, base = Base, max = max(Base, ana_config:integer("ANA_PY_PREWARM_MAX", 16))}}.

handle_call({checkout, Client}, From, St = #st{ready = [{Port, Pid} | Rest]}) ->
    %% Transfers port ownership to the client: messages now go to it.
    case catch erlang:port_connect(Port, Client) of
        true ->
            unlink(Port),
            self() ! refill,
            {reply, {ok, Port, Pid}, St#st{ready = Rest}};
        _ ->
            ana_py:kill({Port, Pid}),
            self() ! refill,
            handle_call({checkout, Client}, From, St#st{ready = Rest})
    end;
handle_call({checkout, _}, _From, St = #st{target = T, max = Max}) ->
    self() ! refill,
    {reply, empty, St#st{target = min(Max, max(1, T * 2)), empty = St#st.empty + 1, empties = St#st.empties + 1}};
handle_call(status, _From, St) ->
    {reply, #{ready => length(St#st.ready), target => St#st.target, warming => St#st.warming,
              base => St#st.base, max => St#st.max, empty_checkouts => St#st.empties}, St}.

handle_cast(_, St) -> {noreply, St}.

handle_info(refill, St = #st{target = T, ready = R, warming = W}) when length(R) + W < T ->
    Pool = self(),
    %% Opens outside the pool process so it is never blocked (~30-80 ms each).
    _ = spawn_link(fun() ->
        case ana_py:open() of
            {ok, Port, Pid} ->
                true = erlang:port_connect(Port, Pool),
                unlink(Port),
                Pool ! {warmed, Port, Pid};
            {error, Reason} ->
                Pool ! {failed, Reason}
        end
    end),
    handle_info(refill, St#st{warming = W + 1});
handle_info(refill, St) ->
    {noreply, St};
handle_info(shrink, St = #st{empty = 0, target = T, base = B}) when T > B ->
    erlang:send_after(?SHRINK_MS, self(), shrink),
    T2 = max(B, T div 2),
    {Keep, Extra} = split(T2, St#st.ready),
    _ = [begin unlink(P), ana_py:kill(X) end || X = {P, _} <- Extra],
    {noreply, St#st{target = T2, ready = Keep}};
handle_info(shrink, St) ->
    erlang:send_after(?SHRINK_MS, self(), shrink),
    {noreply, St#st{empty = 0}};
handle_info({warmed, Port, Pid}, St) ->
    link(Port),
    {noreply, St#st{ready = [{Port, Pid} | St#st.ready], warming = St#st.warming - 1}};
handle_info({failed, Reason}, St) ->
    logger:error("could not warm a Python process: ~0p", [Reason]),
    erlang:send_after(5000, self(), refill),
    {noreply, St#st{warming = St#st.warming - 1}};
handle_info({Port, {exit_status, _}}, St) ->
    self() ! refill,
    {noreply, St#st{ready = lists:keydelete(Port, 1, St#st.ready)}};
handle_info({'EXIT', _, normal}, St) ->
    {noreply, St};
handle_info({'EXIT', Port, _}, St) when is_port(Port) ->
    self() ! refill,
    {noreply, St#st{ready = lists:keydelete(Port, 1, St#st.ready)}};
handle_info({'EXIT', _Warmer, Reason}, St) ->
    handle_info({failed, Reason}, St);
handle_info(_, St) ->
    {noreply, St}.

split(N, L) when length(L) =< N -> {L, []};
split(N, L) -> lists:split(N, L).

terminate(_, St) ->
    _ = [ana_py:kill(P) || P <- St#st.ready],
    ok.
