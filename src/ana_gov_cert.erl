%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% The key of one A1 certificate in memory (spec 072, T-072-01, RNF-072-01): a process per certificate and node,
%% loaded at the first use (decrypted by the vault, read by ana_pkcs12) and dropped after 10 minutes without use.
%% Signing happens inside it, so the key never travels in a message; the only other holder is the TLS connection the
%% core opens to the government service with it (tls_opts/3).
-module(ana_gov_cert).
-behaviour(gen_server).
-export([start_link/1, sign/4, tls_opts/3, certificate/1, drop/1, decrypt/2]).
-export([init/1, handle_call/3, handle_cast/2, handle_info/2]).

-define(IDLE_MS, 600000).
-define(GROUP(Id), {ana_gov_cert, Id}).

start_link(Id) -> gen_server:start_link(?MODULE, Id, []).

%% Signs Xml at the element with Id Ref (<<>>: the whole document) with the options of the service.
-spec sign(integer(), binary(), binary(), map()) -> {ok, binary()} | {error, term()}.
sign(Id, Xml, Ref, Opts) -> call(Id, {sign, Xml, Ref, Opts}).

%% TLS options with this certificate for Host, checked against the PEM roots of the service.
-spec tls_opts(integer(), binary(), binary() | null) -> {ok, list()} | {error, term()}.
tls_opts(Id, Host, Roots) -> call(Id, {tls, Host, Roots}).

-spec certificate(integer()) -> {ok, binary()} | {error, term()}.
certificate(Id) -> call(Id, certificate).

%% Replaced or revoked: forget the key on every node.
-spec drop(integer()) -> ok.
drop(Id) ->
    _ = [gen_server:cast(P, drop) || P <- pg:get_members(ana_events, ?GROUP(Id))],
    ok.

call(Id, Msg) ->
    case pid(Id) of
        {ok, Pid} ->
            try gen_server:call(Pid, Msg, 30000)
            catch exit:{noproc, _} -> {error, unavailable};
                  exit:{normal, _} -> call(Id, Msg)            % dropped while asking: load again
            end;
        E -> E
    end.

pid(Id) ->
    case pg:get_local_members(ana_events, ?GROUP(Id)) of
        [P | _] -> {ok, P};
        [] ->
            case ana_gov_cert_sup:start(Id) of
                {ok, P} -> {ok, P};
                {error, {load, Why}} -> {error, Why};
                {error, Why} -> {error, Why}
            end
    end.

init(Id) ->
    case load(Id) of
        {ok, Cert, Key} ->
            ok = pg:join(ana_events, ?GROUP(Id), self()),
            {ok, #{id => Id, cert => Cert, key => Key}, ?IDLE_MS};
        {error, Why} -> {stop, {load, Why}}
    end.

handle_call({sign, Xml, Ref, Opts}, _From, S = #{cert := C, key := K}) ->
    R = try ana_xmldsig:sign(Xml, Ref, C, K, Opts)
        catch _:Why -> {error, {sign, Why}}
        end,
    {reply, R, S, ?IDLE_MS};
handle_call({tls, Host, Roots}, _From, S = #{cert := C, key := K}) ->
    {reply, {ok, ana_gov_http:ssl_opts(C, K, {Host, Roots})}, S, ?IDLE_MS};
handle_call(certificate, _From, S = #{cert := C}) ->
    {reply, {ok, C}, S, ?IDLE_MS};
handle_call(_, _, S) -> {reply, {error, unknown}, S, ?IDLE_MS}.

handle_cast(drop, S) -> {stop, normal, S};
handle_cast(_, S) -> {noreply, S, ?IDLE_MS}.

handle_info(timeout, S) -> {stop, normal, S};
handle_info(_, S) -> {noreply, S, ?IDLE_MS}.

%% The file and the password from the database, decrypted with the master key; the key read from the file.
load(Id) ->
    case ana_db:one("SELECT file_cipher, file_nonce, file_tag, pass_cipher, pass_nonce, pass_tag, status "
                    "FROM gov.certificate WHERE id = $1", [Id]) of
        {ok, #{<<"status">> := <<"revoked">>}} -> {error, revoked};
        {ok, #{} = R} ->
            case decrypt(Id, R) of
                {ok, Pfx, Pass} ->
                    case ana_pkcs12:read(Pfx, Pass) of
                        {ok, #{cert := C, key := K}} -> {ok, C, K};
                        {error, Why} -> {error, Why}
                    end;
                E -> E
            end;
        {ok, undefined} -> {error, not_found};
        _ -> {error, database}
    end.

%% The vault's AES-256-GCM with the authenticated data "ana-vault:gov-cert:<id>:file" and "…:password": a value moved to
%% another row or column does not open.
-spec decrypt(integer(), map()) -> {ok, binary(), binary()} | {error, term()}.
decrypt(Id, R) ->
    case ana_vault:master_key() of
        undefined -> {error, vault_off};
        MK ->
            IdB = integer_to_binary(Id),
            F = fun(Prefix) ->
                        ana_vault:decrypt(<<"gov-cert">>, <<IdB/binary, ":", Prefix/binary>>,
                                          {b(R, <<"file_cipher">>, Prefix), b(R, <<"file_nonce">>, Prefix),
                                           b(R, <<"file_tag">>, Prefix)}, MK)
                end,
            case {F(<<"file">>), F(<<"password">>)} of
                {{ok, Pfx}, {ok, Pass}} -> {ok, Pfx, Pass};
                _ -> {error, vault_mismatch}
            end
    end.

%% ana_db returns bytea in base64; the column of the file or of the password.
b(R, <<"file_", Col/binary>>, <<"file">>) -> base64:decode(maps:get(<<"file_", Col/binary>>, R));
b(R, <<"file_", Col/binary>>, <<"password">>) -> base64:decode(maps:get(<<"pass_", Col/binary>>, R)).
