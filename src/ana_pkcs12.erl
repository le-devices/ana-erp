%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Reading a PKCS#12 (.pfx/.p12) A1 certificate inside the core (spec 072, T-072-01).
%%
%% The runtime image has no openssl command line and the private key must not leave the core, so the file is read here:
%% PFX → AuthenticatedSafe → SafeContents → SafeBag, over a small BER decoder (indefinite lengths and constructed
%% OCTET STRINGs are common in files made by browsers and by Windows). Ciphers accepted:
%%   - PBES2 (PBKDF2-HMAC-SHA1/SHA256 + AES-128/256-CBC or 3DES-CBC), the OpenSSL 3 default; password as UTF-8;
%%   - the PKCS#12 PBE of RFC 7292 appendix B with 3DES and RC2-40; password as BMPString with two null bytes.
%% The MAC of the file is checked first, so a wrong password is told as a wrong password and not as a corrupt file.
-module(ana_pkcs12).
-export([read/2, cert_info/1, kdf/6, key_matches/2]).

-include_lib("public_key/include/public_key.hrl").

-define(OID_DATA, {1, 2, 840, 113549, 1, 7, 1}).
-define(OID_ENCRYPTED_DATA, {1, 2, 840, 113549, 1, 7, 6}).
-define(OID_KEY_BAG, {1, 2, 840, 113549, 1, 12, 10, 1, 1}).
-define(OID_SHROUDED_KEY_BAG, {1, 2, 840, 113549, 1, 12, 10, 1, 2}).
-define(OID_CERT_BAG, {1, 2, 840, 113549, 1, 12, 10, 1, 3}).
-define(OID_X509_CERT, {1, 2, 840, 113549, 1, 9, 22, 1}).
-define(OID_PBES2, {1, 2, 840, 113549, 1, 5, 13}).
-define(OID_PBKDF2, {1, 2, 840, 113549, 1, 5, 12}).
-define(OID_PBE_3DES, {1, 2, 840, 113549, 1, 12, 1, 3}).
-define(OID_PBE_RC2_40, {1, 2, 840, 113549, 1, 12, 1, 6}).
-define(OID_HMAC_SHA1, {1, 2, 840, 113549, 2, 7}).
-define(OID_HMAC_SHA256, {1, 2, 840, 113549, 2, 9}).
-define(OID_AES128_CBC, {2, 16, 840, 1, 101, 3, 4, 1, 2}).
-define(OID_AES256_CBC, {2, 16, 840, 1, 101, 3, 4, 1, 42}).
-define(OID_DES3_CBC, {1, 2, 840, 113549, 3, 7}).
-define(OID_SHA1, {1, 3, 14, 3, 2, 26}).
-define(OID_SHA256, {2, 16, 840, 1, 101, 3, 4, 2, 1}).
-define(OID_ICP_CNPJ, {2, 16, 76, 1, 3, 3}).
-define(OID_ICP_PF, {2, 16, 76, 1, 3, 1}).
-define(OID_ICP_RESPONSIBLE, {2, 16, 76, 1, 3, 4}).

-type result() :: #{cert := binary(), key := #'RSAPrivateKey'{}, chain := [binary()]}.

%% The certificate (DER), its RSA key and the other certificates (the chain), or an error the person understands:
%% wrong_password, no_key, no_certificate, key_mismatch, {unsupported, What} or corrupt.
-spec read(binary(), binary()) -> {ok, result()} | {error, term()}.
read(Pfx, Password) when is_binary(Pfx), is_binary(Password) ->
    try
        [Version, AuthSafe | MacPart] = seq(full(Pfx)),
        int(Version) =:= 3 orelse throw({unsupported, version}),
        [CType, Wrapped] = seq(AuthSafe),
        oid(CType) =:= ?OID_DATA orelse throw({unsupported, public_key_integrity}),
        Data = octets(explicit(Wrapped)),
        case MacPart of
            [Mac] -> check_mac(Mac, Data, Password);
            [] -> ok
        end,
        Bags = lists:append([safe_contents(CI, Password) || CI <- seq(full(Data))]),
        Keys = [K || {key, K} <- Bags],
        Certs = [C || {cert, C} <- Bags],
        Keys =/= [] orelse throw(no_key),
        Certs =/= [] orelse throw(no_certificate),
        [Key | _] = Keys,
        case [C || C <- Certs, key_matches(Key, C)] of
            [Cert | _] -> {ok, #{cert => Cert, key => Key, chain => Certs -- [Cert]}};
            [] -> throw(key_mismatch)
        end
    catch
        throw:Reason -> {error, Reason};
        error:_ -> {error, corrupt}
    end.

%% ------------------------------------------------------------------ MAC

check_mac(Mac, Data, Password) ->
    [DigestInfo, Salt | Rest] = seq(Mac),
    [AlgId, Digest] = seq(DigestInfo),
    Iter = case Rest of
               [I] -> int(I);
               [] -> 1
           end,
    Hash = hash_of(oid(hd(seq(AlgId)))),
    Key = kdf(Hash, bmp(Password), octets(Salt), Iter, 3, hash_len(Hash)),
    case crypto:mac(hmac, Hash, Key, Data) =:= octets(Digest) of
        true -> ok;
        false -> throw(wrong_password)
    end.

hash_of(?OID_SHA1) -> sha;
hash_of(?OID_SHA256) -> sha256;
hash_of(Other) -> throw({unsupported, {mac, Other}}).

hash_len(sha) -> 20;
hash_len(sha256) -> 32.

%% ------------------------------------------------------------------ contents

safe_contents(CI, Password) ->
    [CType | Rest] = seq(CI),
    case oid(CType) of
        ?OID_DATA ->
            [Wrapped] = Rest,
            bags(octets(explicit(Wrapped)), Password);
        ?OID_ENCRYPTED_DATA ->
            [Wrapped] = Rest,
            [_Version, EncInfo | _] = seq(explicit(Wrapped)),
            [_Type, AlgId, Content] = seq(EncInfo),
            bags(decrypt(AlgId, octets(Content), Password), Password);
        Other -> throw({unsupported, {content, Other}})
    end.

bags(SafeContents, Password) ->
    lists:filtermap(fun(Bag) -> bag(Bag, Password) end, seq(full(SafeContents))).

bag(Bag, Password) ->
    [Id, Value | _Attrs] = seq(Bag),
    case oid(Id) of
        ?OID_KEY_BAG -> {true, {key, private_key(raw(explicit(Value)))}};
        ?OID_SHROUDED_KEY_BAG ->
            [AlgId, Enc] = seq(explicit(Value)),
            {true, {key, private_key(decrypt(AlgId, octets(Enc), Password))}};
        ?OID_CERT_BAG ->
            [CertType, CertValue] = seq(explicit(Value)),
            case oid(CertType) of
                ?OID_X509_CERT -> {true, {cert, octets(explicit(CertValue))}};
                _ -> false
            end;
        _ -> false
    end.

%% PrivateKeyInfo (PKCS#8) → RSAPrivateKey. ICP-Brasil A1 keys are RSA.
private_key(Der) ->
    [_Version, AlgId, Key | _] = seq(full(Der)),
    case oid(hd(seq(AlgId))) of
        {1, 2, 840, 113549, 1, 1, 1} -> public_key:der_decode('RSAPrivateKey', octets(Key));
        Other -> throw({unsupported, {key, Other}})
    end.

%% ------------------------------------------------------------------ ciphers

decrypt(AlgId, Data, Password) ->
    [Oid | Params] = seq(AlgId),
    Plain = case oid(Oid) of
                ?OID_PBES2 -> pbes2(hd(Params), Data, Password);
                ?OID_PBE_3DES -> pkcs12_pbe(des_ede3_cbc, 24, hd(Params), Data, Password);
                ?OID_PBE_RC2_40 -> pkcs12_pbe(rc2_cbc, 5, hd(Params), Data, Password);
                Other -> throw({unsupported, {cipher, Other}})
            end,
    unpad(Plain).

pbes2(Params, Data, Password) ->
    [Kdf, Scheme] = seq(Params),
    [KdfOid, KdfParams] = seq(Kdf),
    oid(KdfOid) =:= ?OID_PBKDF2 orelse throw({unsupported, {kdf, oid(KdfOid)}}),
    [SchemeOid, IvNode] = seq(Scheme),
    {Cipher, KeyLen} = case oid(SchemeOid) of
                           ?OID_AES128_CBC -> {aes_128_cbc, 16};
                           ?OID_AES256_CBC -> {aes_256_cbc, 32};
                           ?OID_DES3_CBC -> {des_ede3_cbc, 24};
                           Other -> throw({unsupported, {cipher, Other}})
                       end,
    [Salt, Iter | Opt] = seq(KdfParams),
    Prf = lists:foldl(fun(N, Acc) ->
                              case is_seq(N) of
                                  true ->
                                      case oid(hd(seq(N))) of
                                          ?OID_HMAC_SHA1 -> sha;
                                          ?OID_HMAC_SHA256 -> sha256;
                                          O -> throw({unsupported, {prf, O}})
                                      end;
                                  false -> Acc
                              end
                      end, sha, Opt),
    Key = crypto:pbkdf2_hmac(Prf, Password, octets(Salt), int(Iter), KeyLen),
    crypto:crypto_one_time(Cipher, Key, octets(IvNode), Data, false).

pkcs12_pbe(Cipher, KeyLen, Params, Data, Password) ->
    [Salt, Iter] = seq(Params),
    lists:member(Cipher, crypto:supports(ciphers)) orelse throw({unsupported, {cipher, Cipher}}),
    P = bmp(Password),
    Key = kdf(sha, P, octets(Salt), int(Iter), 1, KeyLen),
    Iv = kdf(sha, P, octets(Salt), int(Iter), 2, 8),
    crypto:crypto_one_time(Cipher, Key, Iv, Data, false).

unpad(<<>>) -> throw(wrong_password);
unpad(Bin) ->
    N = binary:last(Bin),
    Size = byte_size(Bin),
    case N >= 1 andalso N =< 16 andalso N =< Size andalso binary:part(Bin, Size - N, N) =:= binary:copy(<<N>>, N) of
        true -> binary:part(Bin, 0, Size - N);
        false -> throw(wrong_password)
    end.

%% The password as BMPString (UTF-16 big endian) with the two null bytes at the end, as RFC 7292 B.1 asks.
bmp(Password) ->
    <<(unicode:characters_to_binary(Password, utf8, {utf16, big}))/binary, 0, 0>>.

%% RFC 7292 appendix B.2: the PKCS#12 key derivation. Id: 1 key, 2 IV, 3 MAC key.
-spec kdf(sha | sha256, binary(), binary(), pos_integer(), 1..3, pos_integer()) -> binary().
kdf(Hash, P0, S0, Iter, Id, N) ->
    U = hash_len(Hash),
    V = 64,
    D = binary:copy(<<Id>>, V),
    S = fill(S0, V),
    P = fill(P0, V),
    I0 = <<S/binary, P/binary>>,
    C = (N + U - 1) div U,
    {Out, _} = lists:foldl(fun(_, {Acc, I}) ->
                                   A = iterate(Hash, <<D/binary, I/binary>>, Iter),
                                   B = binary:part(fill(A, V), 0, V),
                                   BInt = binary:decode_unsigned(B),
                                   I1 = << <<(((binary:decode_unsigned(Blk) + BInt + 1) band ((1 bsl (V * 8)) - 1))):(V * 8)>>
                                           || <<Blk:V/binary>> <= I >>,
                                   {<<Acc/binary, A/binary>>, I1}
                           end, {<<>>, I0}, lists:seq(1, C)),
    binary:part(Out, 0, N).

iterate(Hash, Data, 1) -> crypto:hash(Hash, Data);
iterate(Hash, Data, N) -> iterate(Hash, crypto:hash(Hash, Data), N - 1).

%% Bin repeated to the next multiple of V bytes (empty stays empty).
fill(<<>>, _) -> <<>>;
fill(Bin, V) ->
    Len = V * ((byte_size(Bin) + V - 1) div V),
    binary:part(binary:copy(Bin, (Len div byte_size(Bin)) + 1), 0, Len).

%% ------------------------------------------------------------------ key and certificate

-spec key_matches(#'RSAPrivateKey'{}, binary()) -> boolean().
key_matches(#'RSAPrivateKey'{modulus = N, publicExponent = E}, CertDer) ->
    try public_key_of(CertDer) of
        #'RSAPublicKey'{modulus = N, publicExponent = E} -> true;
        _ -> false
    catch _:_ -> false
    end.

public_key_of(Der) ->
    #'OTPCertificate'{tbsCertificate = Tbs} = public_key:pkix_decode_cert(Der, otp),
    #'OTPSubjectPublicKeyInfo'{subjectPublicKey = Pub} = Tbs#'OTPTBSCertificate'.subjectPublicKeyInfo,
    Pub.

%% What the system keeps open about a certificate: names, serial, validity and the ICP-Brasil holder document.
-spec cert_info(binary()) -> map().
cert_info(Der) ->
    #'OTPCertificate'{tbsCertificate = Tbs} = public_key:pkix_decode_cert(Der, otp),
    #'OTPTBSCertificate'{serialNumber = Serial, subject = Subject, issuer = Issuer,
                         validity = #'Validity'{notBefore = NB, notAfter = NA}, extensions = Exts} = Tbs,
    Others = other_names(Exts),
    Cnpj = digits(proplists:get_value(?OID_ICP_CNPJ, Others)),
    Cpf = case proplists:get_value(?OID_ICP_PF, Others) of
              undefined ->
                  case proplists:get_value(?OID_ICP_RESPONSIBLE, Others) of
                      undefined -> undefined;
                      R -> cpf_of(R)
                  end;
              P -> cpf_of(P)
          end,
    #{subject => common_name(Subject), issuer => common_name(Issuer),
      serial => integer_to_binary(Serial, 16), not_before => time(NB), not_after => time(NA),
      cnpj => Cnpj, cpf => Cpf,
      sha256 => binary:encode_hex(crypto:hash(sha256, Der), lowercase)}.

%% ICP-Brasil person data: birth date (8), CPF (11), NIS (11), RG (15)…
cpf_of(Bin) when byte_size(Bin) >= 19 -> digits(binary:part(Bin, 8, 11));
cpf_of(_) -> undefined.

digits(undefined) -> undefined;
digits(Bin) ->
    case << <<C>> || <<C>> <= Bin, C >= $0, C =< $9 >> of
        <<>> -> undefined;
        D -> D
    end.

other_names(asn1_NOVALUE) -> [];
other_names(Exts) ->
    case [V || #'Extension'{extnID = ?'id-ce-subjectAltName', extnValue = V} <- Exts] of
        [Names | _] when is_list(Names) ->
            [{Oid, leaf(Value)} || {otherName, #'AnotherName'{'type-id' = Oid, value = Value}} <- Names];
        _ -> []
    end.

%% The value of an otherName: [0] EXPLICIT wrapping an OCTET STRING or a string type; the innermost bytes.
leaf(Bin) when is_binary(Bin) ->
    try leaf_node(full(Bin)) catch _:_ -> Bin end;
leaf(_) -> undefined.

leaf_node({_, _, Bytes}) when is_binary(Bytes) -> Bytes;
leaf_node({_, _, [Child | _]}) -> leaf_node(Child).

common_name({rdnSequence, Rdns}) ->
    case [V || Set <- Rdns, #'AttributeTypeAndValue'{type = ?'id-at-commonName', value = V} <- Set] of
        [V | _] -> to_bin(V);
        [] -> <<>>
    end.

to_bin({_, S}) -> to_bin(S);
to_bin(S) when is_binary(S) -> S;
to_bin(S) when is_list(S) -> unicode:characters_to_binary(S).

%% {utcTime, "YYMMDDHHMMSSZ"} | {generalTime, "YYYYMMDDHHMMSSZ"} → calendar:datetime().
time({utcTime, [Y1, Y2 | R]}) ->
    YY = list_to_integer([Y1, Y2]),
    dt((if YY >= 50 -> 1900; true -> 2000 end) + YY, R);
time({generalTime, [A, B, C, D | R]}) -> dt(list_to_integer([A, B, C, D]), R).

dt(Y, [Mo1, Mo2, D1, D2, H1, H2, Mi1, Mi2, S1, S2 | _]) ->
    {{Y, list_to_integer([Mo1, Mo2]), list_to_integer([D1, D2])},
     {list_to_integer([H1, H2]), list_to_integer([Mi1, Mi2]), list_to_integer([S1, S2])}}.

%% ------------------------------------------------------------------ BER

%% A node: {Class, Tag, Value}; Value is the content bytes (primitive) or the list of child nodes (constructed).
full(Bin) ->
    {Node, _Rest} = ber(Bin),
    Node.

ber(<<B, R0/binary>>) ->
    Class = B bsr 6,
    Cons = (B bsr 5) band 1,
    {Tag, R1} = case B band 31 of
                    31 -> high_tag(R0, 0);
                    T -> {T, R0}
                end,
    case R1 of
        <<16#80, R2/binary>> when Cons =:= 1 ->
            {Children, R3} = until_eoc(R2, []),
            {{Class, Tag, Children}, R3};
        _ ->
            {Len, R2} = len(R1),
            <<Content:Len/binary, R3/binary>> = R2,
            Value = case Cons of
                        1 -> children(Content);
                        0 -> Content
                    end,
            {{Class, Tag, Value}, R3}
    end.

high_tag(<<1:1, N:7, R/binary>>, Acc) -> high_tag(R, (Acc bsl 7) bor N);
high_tag(<<0:1, N:7, R/binary>>, Acc) -> {(Acc bsl 7) bor N, R}.

len(<<0:1, L:7, R/binary>>) -> {L, R};
len(<<1:1, N:7, R/binary>>) when N > 0, N =< 4 ->
    <<L:N/unit:8, R1/binary>> = R,
    {L, R1}.

until_eoc(<<0, 0, R/binary>>, Acc) -> {lists:reverse(Acc), R};
until_eoc(Bin, Acc) ->
    {N, R} = ber(Bin),
    until_eoc(R, [N | Acc]).

children(<<>>) -> [];
children(Bin) ->
    {N, R} = ber(Bin),
    [N | children(R)].

seq({0, 16, Children}) when is_list(Children) -> Children;
seq({0, 17, Children}) when is_list(Children) -> Children;
seq(_) -> throw(corrupt).

is_seq({0, 16, C}) -> is_list(C);
is_seq(_) -> false.

%% [0] EXPLICIT: the single node inside.
explicit({2, 0, [Inner]}) -> Inner;
explicit(_) -> throw(corrupt).

%% The bytes of an OCTET STRING (or [0] IMPLICIT one), joined when constructed.
octets({_, _, Bytes}) when is_binary(Bytes) -> Bytes;
octets({_, _, Children}) -> iolist_to_binary([octets(C) || C <- Children]).

%% A node encoded again in DER-like form (for a PrivateKeyInfo held in a keyBag; definite lengths are rebuilt).
raw({Class, Tag, Value}) ->
    {Cons, Content} = case Value of
                          B when is_binary(B) -> {0, B};
                          L -> {1, iolist_to_binary([raw(C) || C <- L])}
                      end,
    true = Tag < 31,
    <<Class:2, Cons:1, Tag:5, (enc_len(byte_size(Content)))/binary, Content/binary>>.

enc_len(L) when L < 128 -> <<L>>;
enc_len(L) ->
    B = binary:encode_unsigned(L),
    <<1:1, (byte_size(B)):7, B/binary>>.

int({0, 2, Bytes}) when is_binary(Bytes) ->
    S = bit_size(Bytes),
    <<I:S/signed>> = Bytes,
    I.

oid({0, 6, Bytes}) when is_binary(Bytes) -> oid_decode(Bytes);
oid(_) -> throw(corrupt).

oid_decode(Bytes) ->
    [First | Rest] = arcs(Bytes, 0, []),
    {X, Y} = if First < 40 -> {0, First}; First < 80 -> {1, First - 40}; true -> {2, First - 80} end,
    list_to_tuple([X, Y | Rest]).

arcs(<<>>, _, Acc) -> lists:reverse(Acc);
arcs(<<1:1, N:7, R/binary>>, Cur, Acc) -> arcs(R, (Cur bsl 7) bor N, Acc);
arcs(<<0:1, N:7, R/binary>>, Cur, Acc) -> arcs(R, 0, [(Cur bsl 7) bor N | Acc]).
