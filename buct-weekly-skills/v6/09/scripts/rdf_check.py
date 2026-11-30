"""Parse the generated RDF as a dataset and test graph membership and source links."""
def validate(folder,ledger):
    try:
        from rdflib import Dataset, Namespace, URIRef, RDF
    except ImportError:
        return {"status":"unavailable","reason":"RDFLib 7+ unavailable; TriG and source ledger have been retained"}
    try:
        ds=Dataset();ds.parse(folder/"nanopublications.trig",format="trig")
        np=Namespace("http://www.nanopub.org/nschema#");prov=Namespace("http://www.w3.org/ns/prov#")
        local=Namespace("urn:buct-nanopub:vocab:");ids=[]
        for claim in ledger["publications"]:
            uri=URIRef(claim["nanopub_id"])
            head,assertion,provenance,pubinfo=[URIRef(str(uri)+"#"+s) for s in ("head","assertion","provenance","pubinfo")]
            g=ds.graph(head)
            if any((uri,p,v) not in g for p,v in ((RDF.type,np.Nanopublication),(np.hasAssertion,assertion),
                    (np.hasProvenance,provenance),(np.hasPublicationInfo,pubinfo))):
                raise ValueError(f"incorrect head graph for {uri}")
            a=ds.graph(assertion);claims=list(a.subjects(RDF.type,RDF.Statement))
            if len(claims)!=1 or any(len(list(a.objects(claims[0],p)))!=1 for p in (RDF.subject,RDF.predicate,RDF.object)):
                raise ValueError("assertion lost its machine-readable subject, predicate or object")
            p=ds.graph(provenance)
            if not list(p.objects(assertion,prov.wasDerivedFrom)) or not list(p.triples((None,local.quote,None))) or not len(ds.graph(pubinfo)):
                raise ValueError("missing source quotation or publication information")
            ids.append(str(uri))
        nq=folder/"nanopublications.nq";ds.serialize(destination=nq,format="nquads")
        reopened=Dataset();reopened.parse(nq,format="nquads")
        if set(ds.quads((None,None,None,None)))!=set(reopened.quads((None,None,None,None))):raise ValueError("N-Quads round trip changed the dataset")
        return {"status":"verified","publications":ids,"quads":sum(1 for _ in ds.quads((None,None,None,None))),"nquads":nq.name}
    except Exception as exc:
        return {"status":"failed","reason":str(exc)}
