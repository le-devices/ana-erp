%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Spec 072 (T-072-01): reading PKCS#12 files made by OpenSSL (the files are generated here, no key is kept in the
%% repository), the ICP-Brasil holder document and the wrong password told as such.
-module(ana_pkcs12_tests).
-include_lib("eunit/include/eunit.hrl").
-include_lib("public_key/include/public_key.hrl").

%% RFC 7292 B.2 key derivation: the known vectors (password "smeg", salt 0A58CF64530D823F, 1 iteration).
kdf_vectors_test() ->
    P = <<0, $s, 0, $m, 0, $e, 0, $g, 0, 0>>,
    S = binary:decode_hex(<<"0A58CF64530D823F">>),
    ?assertEqual(binary:decode_hex(<<"8AAAE6297B6CB04642AB5B077851284EB7128F1A2A7FBCA3">>),
                 ana_pkcs12:kdf(sha, P, S, 1, 1, 24)),
    ?assertEqual(binary:decode_hex(<<"79993DFE048D3B76">>), ana_pkcs12:kdf(sha, P, S, 1, 2, 8)).

openssl() -> os:find_executable("openssl").

tmp() ->
    Dir = filename:join("/tmp", "ana_pkcs12_" ++ integer_to_list(erlang:unique_integer([positive]))),
    ok = filelib:ensure_path(Dir),
    Dir.

sh(Cmd) ->
    Out = os:cmd(Cmd ++ " 2>&1; echo \"<<$?>>\""),
    case string:find(Out, "<<0>>") of
        nomatch -> {error, Out};
        _ -> ok
    end.

%% A certificate like an e-CNPJ A1: otherName 2.16.76.1.3.3 with the CNPJ and 2.16.76.1.3.4 with the responsible.
make_cert(Dir) ->
    ok = sh(io_lib:format(
        "cd ~s && openssl req -x509 -newkey rsa:2048 -nodes -keyout k.pem -out c.pem -days 30 "
        "-subj '/C=BR/O=ICP-Brasil/CN=EMPRESA TESTE LTDA:12345678000195' "
        "-addext 'subjectAltName=otherName:2.16.76.1.3.3;OCTETSTRING:12345678000195,"
        "otherName:2.16.76.1.3.4;OCTETSTRING:0101198012345678909000000000000000000000000000000'", [Dir])),
    {ok, Pem} = file:read_file(filename:join(Dir, "c.pem")),
    [{'Certificate', Der, _}] = public_key:pem_decode(Pem),
    Der.

pfx(Dir, Name, Extra) ->
    case sh(io_lib:format("cd ~s && openssl pkcs12 -export -inkey k.pem -in c.pem -out ~s -passout pass:Segredo-ç1 ~s",
                          [Dir, Name, Extra])) of
        ok ->
            {ok, B} = file:read_file(filename:join(Dir, Name)),
            {ok, B};
        E -> E
    end.

files_test_() ->
    case openssl() of
        false -> [];
        _ ->
            Dir = tmp(),
            Cert = make_cert(Dir),
            {ok, Modern} = pfx(Dir, "modern.pfx", ""),
            {ok, Legacy} = pfx(Dir, "legacy.pfx", "-keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1"),
            Rc2 = pfx(Dir, "rc2.pfx", "-legacy"),
            Pass = <<"Segredo-ç1"/utf8>>,
            [{"AES (PBES2) as OpenSSL 3 makes",
              fun() ->
                      {ok, #{cert := C, key := K, chain := []}} = ana_pkcs12:read(Modern, Pass),
                      ?assertEqual(Cert, C),
                      ?assert(ana_pkcs12:key_matches(K, C)),
                      %% The key signs and the certificate verifies.
                      Sig = public_key:sign(<<"x">>, sha256, K),
                      #'OTPCertificate'{tbsCertificate = Tbs} = public_key:pkix_decode_cert(C, otp),
                      Pub = (Tbs#'OTPTBSCertificate'.subjectPublicKeyInfo)#'OTPSubjectPublicKeyInfo'.subjectPublicKey,
                      ?assert(public_key:verify(<<"x">>, sha256, Sig, Pub))
              end},
             {"3DES (PKCS#12 PBE) as older tools make",
              fun() -> ?assertMatch({ok, #{cert := Cert}}, ana_pkcs12:read(Legacy, Pass)) end},
             {"RC2-40 when the cipher is available",
              fun() ->
                      case Rc2 of
                          {ok, R} -> ?assertMatch({ok, #{cert := Cert}}, ana_pkcs12:read(R, Pass));
                          {error, _} -> ok           % the legacy provider is not installed where the test runs
                      end
              end},
             {"wrong password is told as wrong password",
              fun() ->
                      ?assertEqual({error, wrong_password}, ana_pkcs12:read(Modern, <<"errada">>)),
                      ?assertEqual({error, wrong_password}, ana_pkcs12:read(Legacy, <<"errada">>))
              end},
             {"garbage is corrupt",
              fun() ->
                      ?assertEqual({error, corrupt}, ana_pkcs12:read(<<"isto não é um pfx"/utf8>>, Pass)),
                      ?assertEqual({error, corrupt}, ana_pkcs12:read(binary:part(Modern, 0, 200), Pass))
              end},
             {"ICP-Brasil holder documents",
              fun() ->
                      I = ana_pkcs12:cert_info(Cert),
                      ?assertEqual(<<"12345678000195">>, maps:get(cnpj, I)),
                      ?assertEqual(<<"12345678909">>, maps:get(cpf, I)),
                      ?assertEqual(<<"EMPRESA TESTE LTDA:12345678000195">>, maps:get(subject, I)),
                      {{Y, _, _}, _} = maps:get(not_after, I),
                      ?assert(Y >= 2026)
              end}]
    end.
