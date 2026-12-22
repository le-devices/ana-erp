%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% HTTPS with the client certificate for the government services (spec 072, T-072-03, T-072-06).
%%
%% One request per connection (Connection: close), so a connection never carries another certificate's identity and
%% the answer is told apart in the only way that matters to a fiscal document:
%%   {error, not_sent, Why}: the request never left whole (connection, handshake, write) — sending again is safe;
%%   {error, sent, Why}: it left and no complete answer came — the service may have processed it: consult first
%%   (CA-072-01).
-module(ana_gov_http).
-export([post/5, request/6, ssl_opts/3]).

-include_lib("public_key/include/public_key.hrl").

-define(MAX_RESPONSE, 10 * 1048576).

-spec post(binary(), [{binary(), binary()}], iodata(), list(), pos_integer()) ->
          {ok, pos_integer(), binary()} | {error, not_sent | sent, term()}.
post(Url, Headers, Body, SslOpts, TimeoutMs) -> request(<<"POST">>, Url, Headers, Body, SslOpts, TimeoutMs).

%% Spec 059 (fase 1, etapa 2): the REST services (NFS-e nacional) also read with GET and ask with HEAD. A GET or HEAD
%% carries no body; the answer to a HEAD has none either (only the status matters).
-spec request(binary(), binary(), [{binary(), binary()}], iodata(), list(), pos_integer()) ->
          {ok, pos_integer(), binary()} | {error, not_sent | sent, term()}.
request(Method, Url, Headers, Body, SslOpts, TimeoutMs) ->
    Deadline = erlang:monotonic_time(millisecond) + TimeoutMs,
    #{host := Host, path := Path0} = U = uri_string:parse(Url),
    Port = maps:get(port, U, 443),
    Path = case Path0 of <<>> -> <<"/">>; _ -> Path0 end,
    HostS = binary_to_list(Host),
    case ssl:connect(HostS, Port, [binary, {active, false}, {packet, raw} | SslOpts], TimeoutMs) of
        {error, Why} -> {error, not_sent, {connect, Why}};
        {ok, Sock} ->
            B = iolist_to_binary(Body),
            Length = case {Method, B} of
                         {M, <<>>} when M =:= <<"GET">>; M =:= <<"HEAD">> -> <<>>;
                         _ -> [<<"Content-Length: ">>, integer_to_binary(byte_size(B)), <<"\r\n">>]
                     end,
            Query = case maps:get(query, U, undefined) of undefined -> <<>>; Q -> [<<"?">>, Q] end,
            Req = [Method, <<" ">>, Path, Query, <<" HTTP/1.1\r\nHost: ">>, Host, host_port(Port),
                   <<"\r\nConnection: close\r\n">>, Length,
                   [[K, <<": ">>, V, <<"\r\n">>] || {K, V} <- Headers], <<"\r\n">>, B],
            try
                case ssl:send(Sock, Req) of
                    {error, W} -> {error, not_sent, {send, W}};
                    ok ->
                        case read_response(Sock, <<>>, Deadline, Method =:= <<"HEAD">>) of
                            {ok, Status, RespBody} -> {ok, Status, RespBody};
                            {error, W} -> {error, sent, W}
                        end
                end
            after
                ssl:close(Sock)
            end
    end.

host_port(443) -> <<>>;
host_port(P) -> <<":", (integer_to_binary(P))/binary>>.

read_response(Sock, Acc, Deadline, HeadOnly) ->
    case binary:match(Acc, <<"\r\n\r\n">>) of
        {At, 4} ->
            <<Head:At/binary, _:4/binary, Rest/binary>> = Acc,
            [StatusLine | Lines] = binary:split(Head, <<"\r\n">>, [global]),
            case binary:split(StatusLine, <<" ">>, [global]) of
                [<<"HTTP/1.", _>>, Code | _] ->
                    Hs = [{string:lowercase(string:trim(K)), string:trim(V)}
                          || L <- Lines, [K, V] <- [binary:split(L, <<":">>)]],
                    case HeadOnly of
                        true -> {ok, binary_to_integer(Code), <<>>};
                        false -> body(Sock, binary_to_integer(Code), Hs, Rest, Deadline)
                    end;
                _ -> {error, bad_status_line}
            end;
        nomatch when byte_size(Acc) > 65536 -> {error, headers_too_large};
        nomatch ->
            case recv(Sock, Deadline) of
                {ok, More} -> read_response(Sock, <<Acc/binary, More/binary>>, Deadline, HeadOnly);
                E -> E
            end
    end.

body(Sock, Status, Hs, Got, Deadline) ->
    case {proplists:get_value(<<"transfer-encoding">>, Hs), proplists:get_value(<<"content-length">>, Hs)} of
        {<<"chunked">>, _} -> chunked(Sock, Got, <<>>, Status, Deadline);
        {_, undefined} -> until_close(Sock, Got, Status, Deadline);
        {_, Len0} ->
            case binary_to_integer(Len0) of
                Len when Len > ?MAX_RESPONSE -> {error, too_large};
                Len -> exactly(Sock, Got, Len, Status, Deadline)
            end
    end.

exactly(_Sock, Got, Len, Status, _) when byte_size(Got) >= Len -> {ok, Status, binary:part(Got, 0, Len)};
exactly(Sock, Got, Len, Status, Deadline) ->
    case recv(Sock, Deadline) of
        {ok, More} -> exactly(Sock, <<Got/binary, More/binary>>, Len, Status, Deadline);
        {error, closed} -> {error, truncated};
        E -> E
    end.

until_close(Sock, Got, Status, Deadline) when byte_size(Got) =< ?MAX_RESPONSE ->
    case recv(Sock, Deadline) of
        {ok, More} -> until_close(Sock, <<Got/binary, More/binary>>, Status, Deadline);
        {error, closed} -> {ok, Status, Got};
        E -> E
    end;
until_close(_, _, _, _) -> {error, too_large}.

chunked(Sock, Buf, Out, Status, Deadline) ->
    case binary:match(Buf, <<"\r\n">>) of
        nomatch -> more(Sock, Buf, Deadline, fun(B) -> chunked(Sock, B, Out, Status, Deadline) end);
        {At, 2} ->
            <<SizeLine:At/binary, _:2/binary, Rest/binary>> = Buf,
            [Hex | _] = binary:split(SizeLine, <<";">>),
            case binary_to_integer(string:trim(Hex), 16) of
                0 -> {ok, Status, Out};
                N when byte_size(Out) + N > ?MAX_RESPONSE -> {error, too_large};
                N when byte_size(Rest) >= N + 2 ->
                    <<Chunk:N/binary, _:2/binary, After/binary>> = Rest,
                    chunked(Sock, After, <<Out/binary, Chunk/binary>>, Status, Deadline);
                _ -> more(Sock, Buf, Deadline, fun(B) -> chunked(Sock, B, Out, Status, Deadline) end)
            end
    end.

more(Sock, Buf, Deadline, K) ->
    case recv(Sock, Deadline) of
        {ok, More} -> K(<<Buf/binary, More/binary>>);
        {error, closed} -> {error, truncated};
        E -> E
    end.

recv(Sock, Deadline) ->
    case Deadline - erlang:monotonic_time(millisecond) of
        Left when Left =< 0 -> {error, timeout};
        Left -> ssl:recv(Sock, 0, Left)
    end.

%% The TLS options: the client certificate and key (inside the core only), the server checked against the service's
%% roots (PEM) — ICP-Brasil in production (phase 2) — and its host name.
-spec ssl_opts(binary(), #'RSAPrivateKey'{}, {binary(), binary() | null}) -> list().
ssl_opts(CertDer, Key, {Host, RootsPem}) ->
    Roots = case RootsPem of
                P when is_binary(P), P =/= <<>> -> [D || {'Certificate', D, _} <- public_key:pem_decode(P)];
                _ -> try public_key:cacerts_get() catch _:_ -> [] end
            end,
    [{cert, CertDer}, {key, {'RSAPrivateKey', public_key:der_encode('RSAPrivateKey', Key)}},
     {verify, verify_peer}, {cacerts, Roots}, {depth, 5},
     {versions, ['tlsv1.3', 'tlsv1.2']},
     {server_name_indication, binary_to_list(Host)},
     {customize_hostname_check, [{match_fun, public_key:pkix_verify_hostname_match_fun(https)}]}].
