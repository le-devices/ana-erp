%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% The log of one execution (spec 079): the messages a program gives with ana.log, with their level and the document
%% they are about, the counts per level, the worst level and the summary of a batch (ana.log_summary).
%%
%% Pure functions over a map kept by ana_execution. The core applies the limits (plan.md "Tetos"), never the program:
%% at most 500 messages kept (the counts stay exact), 1,000 characters of text, 2 KB of detail. Everything goes in the
%% execution's own row, in the single write at the end (D3, spec 063) — nothing is written here.
-module(ana_exec_log).
-export([new/0, add/2, summary/2, columns/2, level/1, worst/1]).

-define(MAX_MESSAGES, 500).
-define(MAX_TEXT, 1000).
-define(MAX_DETAIL, 2048).
-define(MAX_OBJECT, 64).
-define(MAX_KEY, 200).
-define(MAX_SUMMARY, 20).
-define(LEVELS, [<<"error">>, <<"warning">>, <<"success">>, <<"info">>]).

-type log() :: #{t0 := integer(), msgs := [map()], kept := non_neg_integer(), counts := #{binary() => non_neg_integer()},
                 refs := [binary()], summary := [map()] | null}.
-export_type([log/0]).

-spec new() -> log().
new() ->
    #{t0 => erlang:monotonic_time(millisecond), msgs => [], kept => 0, counts => #{}, refs => [], summary => null}.

%% A message as the program gave it (the data of the "log" output) → {the message as kept, the log}. The message is
%% returned also when it is not kept (over the limit), so the live screen still shows it.
-spec add(map(), log()) -> {map(), log()}.
add(D, L = #{t0 := T0, msgs := Ms, kept := K, counts := C, refs := Refs}) ->
    Level = level(maps:get(<<"level">>, D, <<"info">>)),
    M0 = #{<<"level">> => Level, <<"text">> => cut(text(maps:get(<<"message">>, D, <<>>)), ?MAX_TEXT),
           <<"at_ms">> => erlang:monotonic_time(millisecond) - T0},
    Object = short(maps:get(<<"object">>, D, null), ?MAX_OBJECT),
    Key = short(maps:get(<<"key">>, D, null), ?MAX_KEY),
    M1 = case {Object, Key} of
             {null, _} -> M0;
             {_, null} -> M0#{<<"object">> => Object};
             _ -> M0#{<<"object">> => Object, <<"key">> => Key}
         end,
    M = case detail(maps:get(<<"detail">>, D, null)) of
            null -> M1;
            Det -> M1#{<<"detail">> => Det}
        end,
    C1 = maps:update_with(Level, fun(N) -> N + 1 end, 1, C),
    Refs1 = case {Object, Key} of
                {null, _} -> Refs;
                {_, null} -> Refs;
                _ -> add_ref(<<Object/binary, ":", Key/binary>>, Refs)
            end,
    case K < ?MAX_MESSAGES of
        true -> {M, L#{msgs := [M | Ms], kept := K + 1, counts := C1, refs := Refs1}};
        false -> {M, L#{counts := C1, refs := Refs1}}
    end.

%% ana.log_summary: [{label, value}] in the order given; a new call replaces the previous one.
-spec summary(term(), log()) -> log().
summary(Lines, L) when is_list(Lines) ->
    Rows = [#{<<"label">> => cut(text(Lb), 80), <<"value">> => value(V)}
            || #{<<"label">> := Lb, <<"value">> := V} <- Lines],
    L#{summary := lists:sublist(Rows, ?MAX_SUMMARY)};
summary(_, L) -> L.

%% The columns of the execution row (plan.md): messages, level_counts, worst_level, summary, doc_refs. An execution
%% that failed counts as an error even when it gave no message.
-spec columns(log(), binary()) -> #{atom() => term()}.
columns(#{msgs := Ms, kept := K, counts := C, refs := Refs, summary := S}, Status) ->
    Total = lists:sum(maps:values(C)),
    %% The note about the messages not kept goes last, after the ones kept (Ms is newest first).
    Kept = case Total > K of
               true -> lists:reverse(Ms, [#{<<"level">> => <<"warning">>, <<"text">> => over_text(Total - K),
                                            <<"at_ms">> => null}]);
               false -> lists:reverse(Ms)
           end,
    Worst = case lists:member(Status, [<<"error">>, <<"timeout">>, <<"aborted">>]) of
                true -> <<"error">>;
                false -> worst(C)
            end,
    #{messages => case Kept of [] -> null; _ -> Kept end,
      level_counts => case map_size(C) of 0 -> null; _ -> C end,
      worst_level => Worst,
      summary => S,
      doc_refs => case Refs of [] -> null; _ -> lists:reverse(Refs) end}.

-spec worst(#{binary() => non_neg_integer()}) -> binary() | null.
worst(C) ->
    case [Lv || Lv <- ?LEVELS, maps:get(Lv, C, 0) > 0] of
        [W | _] -> W;
        [] -> null
    end.

%% The level a program gave, in English or in Portuguese; anything else is information.
-spec level(term()) -> binary().
level(L) when is_binary(L) ->
    case string:lowercase(string:trim(L)) of
        X when X =:= <<"error">>; X =:= <<"erro">> -> <<"error">>;
        X when X =:= <<"warning">>; X =:= <<"warn">>; X =:= <<"aviso">> -> <<"warning">>;
        X when X =:= <<"success">>; X =:= <<"sucesso">>; X =:= <<"ok">> -> <<"success">>;
        _ -> <<"info">>
    end;
level(_) -> <<"info">>.

%% ------------------------------------------------------------------ internal

over_text(N) ->
    unicode:characters_to_binary(io_lib:format("mais ~b mensagem(ns) não guardada(s): o registro guarda até ~b "
                                               "por execução (as contagens incluem todas)", [N, ?MAX_MESSAGES])).

add_ref(R, Refs) ->
    case lists:member(R, Refs) orelse length(Refs) >= 100 of
        true -> Refs;
        false -> [R | Refs]
    end.

text(B) when is_binary(B) -> B;
text(N) when is_integer(N) -> integer_to_binary(N);
text(F) when is_float(F) -> float_to_binary(F, [short]);
text(null) -> <<>>;
text(A) when is_atom(A) -> atom_to_binary(A);
text(T) -> unicode:characters_to_binary(io_lib:format("~0tp", [T])).

short(null, _) -> null;
short(V, Max) ->
    case string:trim(text(V)) of
        <<>> -> null;
        B -> cut(B, Max)
    end.

cut(B0, Max) ->
    %% Text that is not UTF-8 is read as Latin-1, never a crash of the execution.
    B = case unicode:characters_to_binary(B0) of
            U when is_binary(U) -> U;
            _ -> unicode:characters_to_binary(B0, latin1)
        end,
    case string:length(B) > Max of
        true -> <<(unicode:characters_to_binary(string:slice(B, 0, Max - 1)))/binary, "…"/utf8>>;
        false -> B
    end.

detail(null) -> null;
detail(D) when is_map(D); is_list(D) ->
    case iolist_to_binary(json:encode(D)) of
        J when byte_size(J) =< ?MAX_DETAIL -> D;
        _ -> #{<<"truncated">> => true}
    end;
detail(D) -> cut(text(D), ?MAX_DETAIL).

value(V) when is_integer(V); is_float(V) -> V;
value(V) -> cut(text(V), 80).
