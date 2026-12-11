%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 017: URL building (no SSRF), webhook signature, backoff and vault round trip.
-module(ana_connector_tests).
-include_lib("eunit/include/eunit.hrl").

-define(C, #{<<"base_url">> => <<"https://api.bank.example/v2">>, <<"allowed_hosts">> => [<<"files.bank.example">>]}).
-define(URL(P), ana_connector:target_url(?C, P, #{})).

relative_path_joins_base_test() ->
    ?assertEqual({ok, <<"https://api.bank.example/v2/charges">>}, ?URL(<<"/charges">>)),
    ?assertEqual({ok, <<"https://api.bank.example/v2/x?a=1">>}, ana_connector:target_url(?C, <<"/x">>, #{<<"a">> => 1})).

absolute_url_only_for_allowed_hosts_test() ->
    ?assertMatch({ok, _}, ?URL(<<"https://files.bank.example/f.ofx">>)),
    ?assertMatch({ok, _}, ?URL(<<"https://API.bank.example/other">>)),
    ?assertMatch({error, _}, ?URL(<<"https://evil.example/x">>)),
    ?assertMatch({error, _}, ?URL(<<"http://files.bank.example/f">>)).          % never plain http

tricks_are_refused_test() ->
    [?assertMatch({error, _}, ?URL(P)) || P <- [<<"//evil.example/x">>, <<"/../admin">>, <<"https://user@files.bank.example/">>,
                                                <<"/x\r\nHost: evil">>, <<"\\\\evil">>, <<"ftp://files.bank.example/">>,
                                                <<"evil.example/x">>]].

webhook_signature_is_hmac_sha256_of_timestamp_dot_body_test() ->
    Expected = binary:encode_hex(crypto:mac(hmac, sha256, <<"k">>, <<"1700000000.{}">>), lowercase),
    ?assertEqual(Expected, ana_http_hooks:signature(<<"k">>, <<"1700000000">>, <<"{}">>)).

backoff_grows_and_is_capped_test() ->
    ?assertEqual([10, 20, 40, 80], [ana_integration:backoff_s(N) || N <- [1, 2, 3, 4]]),
    ?assertEqual(3600, ana_integration:backoff_s(30)).

vault_round_trip_and_binding_test() ->
    MK = crypto:strong_rand_bytes(32),
    persistent_term:put({ana_vault, key}, MK),
    try
        {C, N, T} = ana_vault:encrypt(<<"bank">>, <<"token">>, <<"s3cr3t">>),
        ?assertNotEqual(<<"s3cr3t">>, C),
        ?assertEqual({ok, <<"s3cr3t">>}, ana_vault:decrypt(<<"bank">>, <<"token">>, {C, N, T}, MK)),
        %% Copied to another connector or key, it does not open (authenticated data).
        ?assertEqual(error, ana_vault:decrypt(<<"other">>, <<"token">>, {C, N, T}, MK)),
        ?assertEqual(error, ana_vault:decrypt(<<"bank">>, <<"password">>, {C, N, T}, MK)),
        ?assertEqual(error, ana_vault:decrypt(<<"bank">>, <<"token">>, {C, N, T}, crypto:strong_rand_bytes(32)))
    after
        persistent_term:erase({ana_vault, key})
    end.

%% Spec 084 (RF-084-06, CA-084-05): the resolved destination of a connector.
-define(DEST(U, Ips), ana_connector:destination(U, fun(_) -> Ips end)).

metadata_and_link_local_are_never_reached_test() ->
    [?assertMatch({error, _}, ?DEST(U, [])) || U <- [<<"http://169.254.169.254/latest/meta-data">>,
                                                    <<"http://[fe80::1]/">>, <<"http://0.0.0.0:8080/">>,
                                                    <<"http://[::]/">>, <<"http://224.0.0.1/">>,
                                                    <<"http://[fd00:ec2::254]/">>, <<"http://[::ffff:169.254.169.254]/">>]].

a_name_resolving_inside_is_refused_test() ->
    ?assertMatch({error, _}, ?DEST(<<"https://api.bank.example/x">>, [{127, 0, 0, 1}])),
    ?assertMatch({error, _}, ?DEST(<<"https://api.bank.example/x">>, [{1, 2, 3, 4}, {169, 254, 169, 254}])),
    ?assertMatch({error, _}, ?DEST(<<"http://127.1/">>, [{127, 0, 0, 1}])),          % short form is a name
    ?assertMatch({error, _}, ?DEST(<<"http://2130706433/">>, [{127, 0, 0, 1}])),
    ?assertMatch({error, _}, ?DEST(<<"https://api.bank.example/">>, [{0, 0, 0, 0, 0, 16#ffff, 16#7f00, 1}])).

what_the_administrator_wrote_literally_is_kept_test() ->
    ?assertEqual(ok, ?DEST(<<"http://localhost:8080/health">>, [{169, 254, 169, 254}])),   % never resolved
    ?assertEqual(ok, ?DEST(<<"http://127.0.0.1:8080/">>, [])),
    ?assertEqual(ok, ?DEST(<<"http://[::1]:8080/">>, [])),
    ?assertEqual(ok, ?DEST(<<"http://smtp-sink:8000/">>, [{172, 18, 0, 5}])),            % private network
    ?assertEqual(ok, ?DEST(<<"https://api.bank.example/">>, [{200, 1, 2, 3}])),
    ?assertEqual(ok, ?DEST(<<"https://unknown.example/">>, [])).
