%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% A small, strict XML parser and the inclusive canonicalization C14N 1.0 (spec 072, T-072-03).
%%
%% The documents sent to the government are built by the ANA itself: UTF-8, no DTD, no entities beyond the five
%% predefined ones and character references. The parser keeps the byte offset where each element ends, so a signature
%% is inserted in the original text without rewriting it (receivers canonicalize anyway).
%%
%% C14N 1.0 (W3C REC-xml-c14n-20010315), without comments, of an element and its descendants:
%%   - namespace declarations in scope are rendered on the apex (inherited from the ancestors) and on a descendant only
%%     when they change the value in scope of the output parent; xmlns="" only to undo a default;
%%   - namespace nodes first (default, then by prefix), then attributes by namespace URI and local name;
%%   - empty elements as start and end tags; text and attribute values escaped as the norm says;
%%   - elements for which Skip(Element) is true are left out (the enveloped-signature transform).
-module(ana_xml).
-export([parse/1, find_by_id/2, find_scoped/2, declare/2, local/1, c14n/2, c14n/3, name/1, attr/2, children/1, text/1,
         find/2, find_all/2]).

-type attr() :: {binary(), binary()}.
-type element() :: {element, binary(), [attr()], [node_()], #{start := non_neg_integer(), stop := non_neg_integer()}}.
-type node_() :: element() | {text, binary()}.
-export_type([element/0]).

%% ------------------------------------------------------------------ parsing

-spec parse(binary()) -> {ok, element()} | {error, binary()}.
parse(Bin) when is_binary(Bin) ->
    try
        Rest0 = skip_prolog(Bin, 0),
        {El, Pos} = parse_element(Bin, Rest0),
        case misc_only(Bin, Pos) of
            true -> {ok, El};
            false -> {error, <<"conteúdo depois do elemento raiz"/utf8>>}
        end
    catch
        throw:{xml, Msg, At} ->
            {error, unicode:characters_to_binary(io_lib:format("XML inválido na posição ~b: ~ts", [At, Msg]))}
    end.

skip_prolog(Bin, P) ->
    P1 = skip_ws(Bin, P),
    case Bin of
        <<_:P1/binary, "<?", _/binary>> -> skip_prolog(Bin, after_(Bin, P1, <<"?>">>));
        <<_:P1/binary, "<!--", _/binary>> -> skip_prolog(Bin, after_(Bin, P1, <<"-->">>));
        <<_:P1/binary, "<!", _/binary>> -> throw({xml, <<"DTD não é aceita"/utf8>>, P1});
        <<_:P1/binary, "<", _/binary>> -> P1;
        _ -> throw({xml, <<"elemento raiz não encontrado"/utf8>>, P1})
    end.

misc_only(Bin, P) ->
    P1 = skip_ws(Bin, P),
    case Bin of
        <<_:P1/binary>> when byte_size(Bin) =:= P1 -> true;
        <<_:P1/binary, "<!--", _/binary>> -> misc_only(Bin, after_(Bin, P1, <<"-->">>));
        <<_:P1/binary, "<?", _/binary>> -> misc_only(Bin, after_(Bin, P1, <<"?>">>));
        _ -> false
    end.

after_(Bin, P, Pat) ->
    case binary:match(Bin, Pat, [{scope, {P, byte_size(Bin) - P}}]) of
        {At, L} -> At + L;
        nomatch -> throw({xml, <<"marcação não terminada"/utf8>>, P})
    end.

skip_ws(Bin, P) ->
    case Bin of
        <<_:P/binary, C, _/binary>> when C =:= $\s; C =:= $\t; C =:= $\n; C =:= $\r -> skip_ws(Bin, P + 1);
        _ -> P
    end.

%% "<" at P: an element and the position after it.
parse_element(Bin, P) ->
    {Name, P1} = name_at(Bin, P + 1),
    {Attrs, P2, Empty} = attributes(Bin, P1, []),
    case Empty of
        true -> {{element, Name, Attrs, [], #{start => P, stop => P2}}, P2};
        false ->
            {Children, P3} = content(Bin, P2, Name, []),
            {{element, Name, Attrs, Children, #{start => P, stop => P3}}, P3}
    end.

name_at(Bin, P) ->
    L = name_len(Bin, P, 0),
    L > 0 orelse throw({xml, <<"nome esperado"/utf8>>, P}),
    {binary:part(Bin, P, L), P + L}.

name_len(Bin, P, L) ->
    case Bin of
        <<_:P/binary, _:L/binary, C, _/binary>> when C =:= $\s; C =:= $\t; C =:= $\n; C =:= $\r; C =:= $>; C =:= $/;
                                                     C =:= $=; C =:= $< -> L;
        <<_:P/binary, _:L/binary, _, _/binary>> -> name_len(Bin, P, L + 1);
        _ -> throw({xml, <<"fim inesperado"/utf8>>, P + L})
    end.

attributes(Bin, P, Acc) ->
    P1 = skip_ws(Bin, P),
    case Bin of
        <<_:P1/binary, "/>", _/binary>> -> {lists:reverse(Acc), P1 + 2, true};
        <<_:P1/binary, ">", _/binary>> -> {lists:reverse(Acc), P1 + 1, false};
        _ ->
            {N, P2} = name_at(Bin, P1),
            P3 = skip_ws(Bin, P2),
            <<_:P3/binary, "=", _/binary>> = Bin,
            P4 = skip_ws(Bin, P3 + 1),
            Q = case Bin of
                    <<_:P4/binary, $", _/binary>> -> <<"\"">>;
                    <<_:P4/binary, $', _/binary>> -> <<"'">>;
                    _ -> throw({xml, <<"valor de atributo sem aspas"/utf8>>, P4})
                end,
            End = case binary:match(Bin, Q, [{scope, {P4 + 1, byte_size(Bin) - P4 - 1}}]) of
                      {E, _} -> E;
                      nomatch -> throw({xml, <<"atributo não terminado"/utf8>>, P4})
                  end,
            Raw = binary:part(Bin, P4 + 1, End - P4 - 1),
            binary:match(Raw, <<"<">>) =:= nomatch orelse throw({xml, <<"< em valor de atributo"/utf8>>, P4}),
            lists:keymember(N, 1, Acc) andalso throw({xml, <<"atributo repetido"/utf8>>, P1}),
            %% Attribute-value normalization (CDATA): literal whitespace becomes a space; references stay what they mean.
            V = unescape(binary:replace(normalize_nl(Raw), [<<"\t">>, <<"\n">>], <<" ">>, [global]), P4),
            attributes(Bin, End + 1, [{N, V} | Acc])
    end.

content(Bin, P, Name, Acc) ->
    case binary:match(Bin, <<"<">>, [{scope, {P, byte_size(Bin) - P}}]) of
        nomatch -> throw({xml, <<"elemento não fechado"/utf8>>, P});
        {Lt, _} ->
            Acc1 = case Lt > P of
                       true -> [{text, unescape(normalize_nl(binary:part(Bin, P, Lt - P)), P)} | Acc];
                       false -> Acc
                   end,
            case Bin of
                <<_:Lt/binary, "</", _/binary>> ->
                    {N, P1} = name_at(Bin, Lt + 2),
                    N =:= Name orelse throw({xml, <<"fechamento não corresponde"/utf8>>, Lt}),
                    P2 = skip_ws(Bin, P1),
                    <<_:P2/binary, ">", _/binary>> = Bin,
                    {merge_text(lists:reverse(Acc1)), P2 + 1};
                <<_:Lt/binary, "<!--", _/binary>> -> content(Bin, after_(Bin, Lt, <<"-->">>), Name, Acc1);
                <<_:Lt/binary, "<![CDATA[", _/binary>> ->
                    E = after_(Bin, Lt, <<"]]>">>),
                    T = normalize_nl(binary:part(Bin, Lt + 9, E - Lt - 12)),
                    content(Bin, E, Name, [{text, T} | Acc1]);
                <<_:Lt/binary, "<?", _/binary>> -> content(Bin, after_(Bin, Lt, <<"?>">>), Name, Acc1);
                _ ->
                    {El, P1} = parse_element(Bin, Lt),
                    content(Bin, P1, Name, [El | Acc1])
            end
    end.

merge_text([{text, A}, {text, B} | T]) -> merge_text([{text, <<A/binary, B/binary>>} | T]);
merge_text([H | T]) -> [H | merge_text(T)];
merge_text([]) -> [].

normalize_nl(B) -> binary:replace(binary:replace(B, <<"\r\n">>, <<"\n">>, [global]), <<"\r">>, <<"\n">>, [global]).

unescape(B, At) ->
    case binary:match(B, <<"&">>) of
        nomatch -> B;
        _ -> iolist_to_binary(unescape_(B, At))
    end.

unescape_(<<>>, _) -> [];
unescape_(<<"&lt;", R/binary>>, At) -> [$< | unescape_(R, At)];
unescape_(<<"&gt;", R/binary>>, At) -> [$> | unescape_(R, At)];
unescape_(<<"&amp;", R/binary>>, At) -> [$& | unescape_(R, At)];
unescape_(<<"&quot;", R/binary>>, At) -> [$" | unescape_(R, At)];
unescape_(<<"&apos;", R/binary>>, At) -> [$' | unescape_(R, At)];
unescape_(<<"&#", R/binary>>, At) ->
    case binary:split(R, <<";">>) of
        [Num, Rest] ->
            Code = case Num of
                       <<"x", Hex/binary>> -> binary_to_integer(Hex, 16);
                       _ -> binary_to_integer(Num)
                   end,
            [unicode:characters_to_binary([Code]) | unescape_(Rest, At)];
        _ -> throw({xml, <<"referência de caractere inválida"/utf8>>, At})
    end;
unescape_(<<"&", _/binary>>, At) -> throw({xml, <<"entidade desconhecida"/utf8>>, At});
unescape_(<<C, R/binary>>, At) -> [C | unescape_(R, At)].

%% ------------------------------------------------------------------ navigation

name({element, N, _, _, _}) -> N.
children({element, _, _, C, _}) -> C.
attr({element, _, A, _, _}, K) -> proplists:get_value(K, A).
text({element, _, _, C, _}) -> iolist_to_binary([T || {text, T} <- C]).

local(N) ->
    case binary:split(N, <<":">>) of
        [_, L] -> L;
        [L] -> L
    end.

%% The first child (by local name), or undefined.
find(El, Local) ->
    case find_all(El, Local) of
        [H | _] -> H;
        [] -> undefined
    end.

find_all(El, Local) -> [C || C = {element, N, _, _, _} <- children(El), local(N) =:= Local].

%% The element whose attribute Id is Id, and the namespace declarations in scope at its parent (its ancestors').
-spec find_by_id(element(), binary()) -> {ok, element(), [attr()]} | not_found.
find_by_id(Root, Id) -> find_scoped(Root, fun(E) -> attr(E, <<"Id">>) =:= Id end).

%% The first element (document order) for which Pred is true, with the namespace declarations in scope at its parent.
-spec find_scoped(element(), fun((element()) -> boolean())) -> {ok, element(), [attr()]} | not_found.
find_scoped(Root, Pred) -> scoped(Root, Pred, []).

scoped(El = {element, _, Attrs, Children, _}, Pred, Scope) ->
    case Pred(El) of
        true -> {ok, El, Scope};
        false ->
            Scope1 = declare(Scope, Attrs),
            lists:foldl(fun(C = {element, _, _, _, _}, not_found) -> scoped(C, Pred, Scope1);
                           (_, Found) -> Found
                        end, not_found, Children)
    end.

%% Namespace declarations ("xmlns" or "xmlns:p") of Attrs over Scope (a list of {prefix-attribute-name, uri}).
declare(Scope, Attrs) ->
    lists:foldl(fun({K, V}, S) ->
                        case is_ns(K) of
                            true -> lists:keystore(K, 1, S, {K, V});
                            false -> S
                        end
                end, Scope, Attrs).

is_ns(<<"xmlns">>) -> true;
is_ns(<<"xmlns:", _/binary>>) -> true;
is_ns(_) -> false.

%% ------------------------------------------------------------------ C14N 1.0

-spec c14n(element(), [attr()]) -> binary().
c14n(El, Inherited) -> c14n(El, Inherited, fun(_) -> false end).

%% Inherited: namespace declarations in scope from the ancestors of El (rendered on El, inclusive C14N).
-spec c14n(element(), [attr()], fun((element()) -> boolean())) -> binary().
c14n(El, Inherited, Skip) ->
    iolist_to_binary(c14n_el(El, Inherited, [{<<"xmlns">>, <<>>}], Skip)).

%% Scope: declarations in scope in the input; Rendered: what the output parent has in scope.
c14n_el(El = {element, Name, Attrs, Children, _}, Scope0, Rendered, Skip) ->
    case Skip(El) of
        true -> [];
        false ->
            Scope = declare(Scope0, Attrs),
            %% Namespace nodes to render: those in scope whose value differs from the rendered parent's.
            NsOut = lists:sort(fun ns_order/2,
                               [{K, V} || {K, V} <- Scope, rendered_value(K, Rendered) =/= V,
                                          not (K =:= <<"xmlns">> andalso V =:= <<>> andalso
                                               rendered_value(K, Rendered) =:= undefined)]),
            Rendered1 = lists:foldl(fun({K, V}, R) -> lists:keystore(K, 1, R, {K, V}) end, Rendered, NsOut),
            Plain = [{K, V} || {K, V} <- Attrs, not is_ns(K)],
            AttrsOut = lists:sort(fun(A, B) -> attr_key(A, Scope) =< attr_key(B, Scope) end, Plain),
            [$<, Name,
             [[$\s, K, "=\"", esc_attr(V), $"] || {K, V} <- NsOut],
             [[$\s, K, "=\"", esc_attr(V), $"] || {K, V} <- AttrsOut],
             $>,
             [case C of
                  {text, T} -> esc_text(T);
                  E -> c14n_el(E, Scope, Rendered1, Skip)
              end || C <- Children],
             "</", Name, $>]
    end.

rendered_value(K, Rendered) -> proplists:get_value(K, Rendered).

%% Default namespace first, then by prefix.
ns_order({<<"xmlns">>, _}, _) -> true;
ns_order(_, {<<"xmlns">>, _}) -> false;
ns_order({A, _}, {B, _}) -> A =< B.

%% Attributes: unqualified first (namespace URI empty), then by URI and local name.
attr_key({K, _}, Scope) ->
    case binary:split(K, <<":">>) of
        [Prefix, Local] -> {proplists:get_value(<<"xmlns:", Prefix/binary>>, Scope, Prefix), Local};
        [Local] -> {<<>>, Local}
    end.

esc_text(T) ->
    binary:replace(binary:replace(binary:replace(binary:replace(T, <<"&">>, <<"&amp;">>, [global]),
                                                 <<"<">>, <<"&lt;">>, [global]),
                                  <<">">>, <<"&gt;">>, [global]),
                   <<"\r">>, <<"&#xD;">>, [global]).

esc_attr(V) ->
    lists:foldl(fun({F, R}, Acc) -> binary:replace(Acc, F, R, [global]) end, V,
                [{<<"&">>, <<"&amp;">>}, {<<"<">>, <<"&lt;">>}, {<<"\"">>, <<"&quot;">>},
                 {<<"\t">>, <<"&#x9;">>}, {<<"\n">>, <<"&#xA;">>}, {<<"\r">>, <<"&#xD;">>}]).
