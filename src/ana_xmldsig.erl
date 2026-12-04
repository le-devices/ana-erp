%% SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
%% SPDX-License-Identifier: AGPL-3.0-or-later
%% Enveloped XML signature (XMLDSig) as the Brazilian government services ask (spec 072, T-072-03):
%% C14N 1.0 inclusive, transforms enveloped-signature + c14n, RSA-SHA1 (NF-e, NFS-e) or RSA-SHA256 (eSocial,
%% EFD-Reinf), and X509Data with the certificate.
%%
%% Placement:
%%   - sibling: the Signature goes right after the referenced element (NF-e: <NFe><infNFe Id=…/><Signature/></NFe>);
%%   - child: the Signature is the last child of the referenced element, or of the root when Ref is <<>> (URI="",
%%     eSocial and EFD-Reinf events).
%% The signature is inserted into the original text; nothing else of the document is rewritten.
-module(ana_xmldsig).
-export([sign/5, verify/1, verify/2]).

-include_lib("public_key/include/public_key.hrl").

-define(DSIG, <<"http://www.w3.org/2000/09/xmldsig#">>).
-define(C14N, <<"http://www.w3.org/TR/2001/REC-xml-c14n-20010315">>).
-define(ENVELOPED, <<"http://www.w3.org/2000/09/xmldsig#enveloped-signature">>).

-type opts() :: #{alg => sha | sha256, placement => sibling | child}.

%% Xml: the document; Ref: the Id of the element signed (<<>>: the whole document); Cert: DER; Key: RSAPrivateKey.
-spec sign(binary(), binary(), binary(), #'RSAPrivateKey'{}, opts()) -> {ok, binary()} | {error, term()}.
sign(Xml, Ref, CertDer, Key, Opts) ->
    Alg = maps:get(alg, Opts, sha),
    Placement = case Ref of
                    <<>> -> child;
                    _ -> maps:get(placement, Opts, sibling)
                end,
    case ana_xml:parse(Xml) of
        {error, _} = E -> E;
        {ok, Root} ->
            case target(Root, Ref) of
                not_found -> {error, {reference_not_found, Ref}};
                {ok, El, Scope} ->
                    Digest = base64:encode(crypto:hash(Alg, ana_xml:c14n(El, Scope, fun is_signature/1))),
                    SignedInfo = signed_info(Alg, Ref, Digest),
                    %% The scope where the Signature lands: the parent's (sibling) or the element's own (child).
                    Outer = case Placement of
                                sibling -> Scope;
                                child -> ana_xml:declare(Scope, attrs(El))
                            end,
                    {ok, SI} = ana_xml:parse(SignedInfo),
                    SIScope = ana_xml:declare(Outer, [{<<"xmlns">>, ?DSIG}]),
                    Canon = ana_xml:c14n(SI, SIScope),
                    Value = base64:encode(public_key:sign(Canon, Alg, Key)),
                    Signature = <<"<Signature xmlns=\"", (?DSIG)/binary, "\">", SignedInfo/binary,
                                  "<SignatureValue>", Value/binary, "</SignatureValue>",
                                  "<KeyInfo><X509Data><X509Certificate>", (base64:encode(CertDer))/binary,
                                  "</X509Certificate></X509Data></KeyInfo></Signature>">>,
                    At = case Placement of
                             sibling -> maps:get(stop, pos(El));
                             child -> end_tag_at(Xml, El)
                         end,
                    {ok, <<(binary:part(Xml, 0, At))/binary, Signature/binary,
                           (binary:part(Xml, At, byte_size(Xml) - At))/binary>>}
            end
    end.

signed_info(Alg, Ref, Digest) ->
    {SigAlg, DigAlg} = case Alg of
                           sha -> {<<"http://www.w3.org/2000/09/xmldsig#rsa-sha1">>,
                                   <<"http://www.w3.org/2000/09/xmldsig#sha1">>};
                           sha256 -> {<<"http://www.w3.org/2001/04/xmldsig-more#rsa-sha256">>,
                                      <<"http://www.w3.org/2001/04/xmlenc#sha256">>}
                       end,
    Uri = case Ref of
              <<>> -> <<>>;
              _ -> <<"#", Ref/binary>>
          end,
    <<"<SignedInfo><CanonicalizationMethod Algorithm=\"", (?C14N)/binary, "\"/>",
      "<SignatureMethod Algorithm=\"", SigAlg/binary, "\"/>",
      "<Reference URI=\"", Uri/binary, "\"><Transforms>",
      "<Transform Algorithm=\"", (?ENVELOPED)/binary, "\"/>",
      "<Transform Algorithm=\"", (?C14N)/binary, "\"/></Transforms>",
      "<DigestMethod Algorithm=\"", DigAlg/binary, "\"/>",
      "<DigestValue>", Digest/binary, "</DigestValue></Reference></SignedInfo>">>.

target(Root, <<>>) -> {ok, Root, []};
target(Root, Ref) -> ana_xml:find_by_id(Root, Ref).

attrs({element, _, A, _, _}) -> A.
pos({element, _, _, _, P}) -> P.

%% The offset of the end tag of El ("</name>" closes at stop).
end_tag_at(Xml, El = {element, Name, _, _, #{start := Start, stop := Stop}}) ->
    case ana_xml:children(El) =:= [] andalso binary:last(binary:part(Xml, Start, Stop - Start - 1)) =:= $/ of
        true -> error(self_closing_target);
        false ->
            Matches = binary:matches(Xml, <<"</", Name/binary>>, [{scope, {Start, Stop - Start}}]),
            {At, _} = lists:last(Matches),
            At
    end.

is_signature(E) -> ana_xml:local(ana_xml:name(E)) =:= <<"Signature">> andalso ana_xml:attr(E, <<"xmlns">>) =:= ?DSIG.

%% ------------------------------------------------------------------ verification

%% Checks every Signature of the document with the certificate it carries: the digest of the reference and the value
%% over SignedInfo. ok, or the first problem found.
-spec verify(binary()) -> ok | {error, term()}.
verify(Xml) -> verify(Xml, undefined).

%% With CertDer, the signature must also have been made with that certificate.
-spec verify(binary(), binary() | undefined) -> ok | {error, term()}.
verify(Xml, Expected) ->
    case ana_xml:parse(Xml) of
        {error, _} = E -> E;
        {ok, Root} ->
            case ana_xml:find_scoped(Root, fun is_signature/1) of
                not_found -> {error, no_signature};
                {ok, Sig, SigScope} -> check(Root, Sig, SigScope, Expected)
            end
    end.

check(Root, Sig, SigScope, Expected) ->
    SI = ana_xml:find(Sig, <<"SignedInfo">>),
    Reference = ana_xml:find(SI, <<"Reference">>),
    Uri = ana_xml:attr(Reference, <<"URI">>),
    Ref = case Uri of
              <<"#", Id/binary>> -> Id;
              _ -> <<>>
          end,
    Alg = case ana_xml:attr(ana_xml:find(SI, <<"SignatureMethod">>), <<"Algorithm">>) of
              <<"http://www.w3.org/2000/09/xmldsig#rsa-sha1">> -> sha;
              <<"http://www.w3.org/2001/04/xmldsig-more#rsa-sha256">> -> sha256;
              Other -> {unsupported, Other}
          end,
    DigAlg = case ana_xml:attr(ana_xml:find(Reference, <<"DigestMethod">>), <<"Algorithm">>) of
                 <<"http://www.w3.org/2000/09/xmldsig#sha1">> -> sha;
                 <<"http://www.w3.org/2001/04/xmlenc#sha256">> -> sha256;
                 O -> {unsupported, O}
             end,
    CertDer = base64:decode(strip(ana_xml:text(ana_xml:find(ana_xml:find(ana_xml:find(Sig, <<"KeyInfo">>),
                                                                         <<"X509Data">>), <<"X509Certificate">>)))),
    if
        not is_atom(Alg) -> {error, Alg};
        not is_atom(DigAlg) -> {error, DigAlg};
        Expected =/= undefined, Expected =/= CertDer -> {error, other_certificate};
        true ->
            case target(Root, Ref) of
                not_found -> {error, {reference_not_found, Ref}};
                {ok, El, Scope} ->
                    Digest = crypto:hash(DigAlg, ana_xml:c14n(El, Scope, fun is_signature/1)),
                    Declared = base64:decode(strip(ana_xml:text(ana_xml:find(Reference, <<"DigestValue">>)))),
                    case Digest =:= Declared of
                        false -> {error, digest_mismatch};
                        true ->
                            SIScope = ana_xml:declare(SigScope, [{K, V} || {K, V} <- attrs(Sig), is_ns(K)]),
                            Canon = ana_xml:c14n(SI, SIScope),
                            Value = base64:decode(strip(ana_xml:text(ana_xml:find(Sig, <<"SignatureValue">>)))),
                            Pub = public_key_of(CertDer),
                            case public_key:verify(Canon, Alg, Value, Pub) of
                                true -> ok;
                                false -> {error, bad_signature}
                            end
                    end
            end
    end.

is_ns(<<"xmlns">>) -> true;
is_ns(<<"xmlns:", _/binary>>) -> true;
is_ns(_) -> false.

strip(B) -> << <<C>> || <<C>> <= B, C =/= $\s, C =/= $\n, C =/= $\r, C =/= $\t >>.

public_key_of(Der) ->
    #'OTPCertificate'{tbsCertificate = Tbs} = public_key:pkix_decode_cert(Der, otp),
    #'OTPSubjectPublicKeyInfo'{subjectPublicKey = Pub} = Tbs#'OTPTBSCertificate'.subjectPublicKeyInfo,
    Pub.
