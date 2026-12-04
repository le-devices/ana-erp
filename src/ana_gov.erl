%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% The government channel of the core (spec 072): the coordinator of the transmissions and the state of the services.
%%
%% Like the integration queue (spec 062): a committed ana.gov.submit wakes this process on every node (NOTIFY ana_wake
%% "gov"); it pokes one worker per service with due transmissions (ana_gov_worker); an Erlang timer wakes it when the
%% next retry is due and a slower safety tick covers a lease that ended on a node that died.
%%
%% T-072-07: the state of each service (up, slow, down) lives in ETS on every node, from what the workers see and from a
%% status consultation every 5 minutes for the services used in the last 24 hours; gov.service_state is written only
%% when the state changes, and the change is told to the other nodes (pg).
-module(ana_gov).
-behaviour(gen_server).
-export([start_link/0, wake_at/1, report/3, states/0, program/2]).
-export([init/1, handle_call/3, handle_cast/2, handle_info/2]).

-define(TABLE, ana_gov_state).
-define(SAFETY_MS, 15000).
-define(STATUS_MS, 300000).
-define(SLOW_MS, 5000).

start_link() -> gen_server:start_link({local, ?MODULE}, ?MODULE, [], []).

%% A worker left a row for later: wake then.
wake_at(Seconds) -> gen_server:cast(?MODULE, {wake_at, Seconds * 1000}).

%% What a worker saw of a service: up (with the time it took) or down (with the reason).
-spec report(binary(), up | down, term()) -> ok.
report(Service, Outcome, Detail) -> gen_server:cast(?MODULE, {report, Service, Outcome, Detail}).

-spec states() -> [map()].
states() ->
    [#{service => S, state => St, failures => F, since => Since, detail => D}
     || {S, St, F, Since, D} <- ets:tab2list(?TABLE)].

init([]) ->
    ?TABLE = ets:new(?TABLE, [named_table, protected, {read_concurrency, true}]),
    ok = ana_events:subscribe(<<"gov">>),
    ok = ana_events:subscribe(gov_state),
    _ = (catch load_states()),
    erlang:send_after(3000, self(), tick),
    erlang:send_after(?STATUS_MS, self(), status_round),
    {ok, #{workers => #{}, timer => undefined, waking => false}}.

load_states() ->
    {ok, Rows} = ana_db:rows("SELECT service, state, since::text AS since, detail FROM gov.service_state", []),
    _ = [ets:insert(?TABLE, {S, binary_to_atom(St), 0, Since, D})
         || #{<<"service">> := S, <<"state">> := St, <<"since">> := Since, <<"detail">> := D} <- Rows],
    ok.

handle_call(_, _, S) -> {reply, ok, S}.

handle_cast({wake_at, Ms}, S) -> {noreply, arm(S, Ms)};
handle_cast({report, Service, Outcome, Detail}, S) ->
    state_seen(Service, Outcome, Detail),
    {noreply, S};
handle_cast(_, S) -> {noreply, S}.

handle_info({ana_event, <<"gov">>, _}, S) -> {noreply, wake_soon(S)};
handle_info({ana_event, gov_state, {Node, Service, State, Since, Detail}}, S) when Node =/= node() ->
    %% Another node saw a change: take it (it already wrote the database).
    ets:insert(?TABLE, {Service, State, 0, Since, Detail}),
    {noreply, S};
handle_info(wake, S) -> {noreply, dispatch(S#{waking := false})};
handle_info(tick, S) ->
    erlang:send_after(?SAFETY_MS, self(), tick),
    {noreply, dispatch(S)};
handle_info(due, S) -> {noreply, dispatch(S#{timer := undefined})};
handle_info(status_round, S) ->
    erlang:send_after(?STATUS_MS, self(), status_round),
    _ = spawn(fun status_round/0),
    {noreply, S};
handle_info({'DOWN', _, process, Pid, _}, S = #{workers := W}) ->
    {noreply, S#{workers := maps:filter(fun(_, P) -> P =/= Pid end, W)}};
handle_info(_, S) -> {noreply, S}.

wake_soon(S = #{waking := true}) -> S;
wake_soon(S) -> self() ! wake, S#{waking := true}.

dispatch(S) ->
    case ana_ha:refusing() of
        true -> S;
        false ->
            S1 = lists:foldl(fun poke_worker/2, S, safe(fun due_services/0, [])),
            case safe(fun next_due_ms/0, null) of
                null -> S1;
                Ms -> arm(S1, Ms)
            end
    end.

poke_worker(Service, S = #{workers := W}) ->
    case maps:find(Service, W) of
        {ok, Pid} -> ana_gov_worker:poke(Pid), S;
        error ->
            case ana_gov_worker_sup:start(Service) of
                {ok, Pid} ->
                    _ = erlang:monitor(process, Pid),
                    ana_gov_worker:poke(Pid),
                    S#{workers := W#{Service => Pid}};
                _ -> S
            end
    end.

arm(S = #{timer := T}, Ms) ->
    Left = case T of
               undefined -> infinity;
               _ -> case erlang:read_timer(T) of false -> infinity; L -> L end
           end,
    Want = max(0, min(Ms, ?SAFETY_MS)),
    case Want < Left of
        true ->
            _ = T =/= undefined andalso erlang:cancel_timer(T),
            S#{timer := erlang:send_after(Want, self(), due)};
        false -> S
    end.

due_services() ->
    {ok, Rows} = ana_db:rows(
        "SELECT DISTINCT service FROM gov.transmission "
        "WHERE status IN ('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable') AND next_at <= now() "
        "  AND (lease_until IS NULL OR lease_until < now())", []),
    [Sv || #{<<"service">> := Sv} <- Rows].

next_due_ms() ->
    {ok, #{<<"ms">> := Ms}} = ana_db:one(
        "SELECT (extract(epoch FROM (min(next_at) - now())) * 1000)::bigint AS ms FROM gov.transmission "
        "WHERE status IN ('queued', 'signed', 'unknown', 'processing', 'unavailable') AND next_at > now()", []),
    Ms.

safe(F, Default) ->
    try F()
    catch C:R -> logger:warning("gov: ~0p:~0p", [C, R]), Default
    end.

%% ------------------------------------------------------------------ state of the services (T-072-07)

state_seen(Service, Outcome, Detail) ->
    {Old, Failures} = case ets:lookup(?TABLE, Service) of
                          [{_, St, F, _, _}] -> {St, F};
                          [] -> {undefined, 0}
                      end,
    {New, F1, Text} = case Outcome of
                          up when is_integer(Detail), Detail > ?SLOW_MS ->
                              {slow, 0, <<"respondeu em "/utf8, (integer_to_binary(Detail))/binary, " ms">>};
                          up -> {up, 0, null};
                          down when Failures + 1 >= 2 -> {down, Failures + 1, text(Detail)};
                          down -> {case Old of undefined -> up; _ -> Old end, Failures + 1, text(Detail)}
                      end,
    case New =:= Old of
        true -> ets:update_element(?TABLE, Service, {3, F1});
        false ->
            Since = iso_now(),
            ets:insert(?TABLE, {Service, New, F1, Since, Text}),
            %% Written only when the state changes (spec 063), and told to the other nodes.
            _ = ana_db:exec("INSERT INTO gov.service_state (service, state, since, detail) VALUES ($1, $2, now(), $3) "
                            "ON CONFLICT (service) DO UPDATE SET state = EXCLUDED.state, since = EXCLUDED.since, "
                            "detail = EXCLUDED.detail", [Service, atom_to_binary(New), Text]),
            ana_events:publish(gov_state, {node(), Service, New, Since, Text}),
            logger:notice("gov: service ~ts is ~p (~ts)", [Service, New, case Text of null -> <<>>; _ -> Text end])
    end,
    ok.

text(B) when is_binary(B) -> B;
text(T) -> unicode:characters_to_binary(io_lib:format("~0p", [T])).

iso_now() -> list_to_binary(calendar:system_time_to_rfc3339(erlang:system_time(second), [{offset, "Z"}])).

%% A status consultation for each active service used in the last 24 hours (or with something in the queue).
status_round() ->
    case ana_ha:refusing() of
        true -> ok;
        false ->
            Rows = safe(fun() ->
                                {ok, R} = ana_db:rows(
                                    "SELECT s.code FROM gov.service s WHERE s.active AND EXISTS (SELECT 1 FROM gov.transmission t "
                                    "WHERE t.service = s.code AND (t.created_at > now() - interval '24 hours' OR t.status IN "
                                    "('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable')))", []),
                                R
                        end, []),
            _ = [catch ana_gov_worker:status(C, undefined) || #{<<"code">> := C} <- Rows],
            ok
    end.

%% ------------------------------------------------------------------ for programs (protocol op "gov")

%% status: a status consultation now; certificate_file: refused and audited (CA-072-05) — the certificate never
%% leaves the core.
program(#{username := Who}, #{<<"action">> := <<"certificate_file">>} = A) ->
    _ = ana_db:exec("INSERT INTO gov.certificate_use (certificate_id, kind, username, detail) "
                    "VALUES ((SELECT id FROM gov.certificate WHERE id = $1), 'read_refused', $2, $3::text::jsonb)",
                    [int_or_null(maps:get(<<"certificate">>, A, null)), Who,
                     iolist_to_binary(json:encode(#{program => maps:get(<<"program">>, A, null)}))]),
    ok = ana_admin:log(Who, <<"gov.certificate.read_refused">>, <<"certificate">>, null, null),
    {error, #{<<"code">> => <<"FORBIDDEN">>,
              <<"message">> => <<"o certificado digital não sai do núcleo: peça a assinatura ou a transmissão (ana.gov.submit)"/utf8>>}};
program(_User, #{<<"action">> := <<"status">>, <<"service">> := Svc}) when is_binary(Svc) ->
    case ana_gov_worker:status(Svc, undefined) of
        {ok, R} -> {ok, R};
        {error, M} -> {error, #{<<"code">> => <<"GOV_STATUS">>, <<"message">> => M}}
    end;
program(_User, #{<<"action">> := <<"states">>}) ->
    {ok, states()};
program(_, _) ->
    {error, #{<<"code">> => <<"INVALID">>, <<"message">> => <<"operação desconhecida do canal com o governo"/utf8>>}}.

int_or_null(N) when is_integer(N) -> N;
int_or_null(_) -> null.
