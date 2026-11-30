"""Write native OOXML revisions for accepted paragraph-local edits and verify both views."""
from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path
from xml.dom import minidom
from zipfile import ZipFile

W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML="http://www.w3.org/XML/1998/namespace"

def visible(node, ids, accept):
    if node.nodeType!=node.ELEMENT_NODE:return ""
    if node.namespaceURI==W:
        kind=node.localName
        if kind in {"del","ins"}:
            own=node.getAttributeNS(W,"id") in ids
            if (kind=="del")==(accept or not own):return ""
        if kind in {"t","delText"}:return "".join(x.data for x in node.childNodes if x.nodeType==x.TEXT_NODE)
    return "".join(visible(x,ids,accept) for x in node.childNodes)

def write_tracked(raw,report,destination):
    from word_revision import mapped_document, elements, node_text
    doc,rows,_,inv=mapped_document(raw)
    existing=[e.getAttributeNS(W,"id") for e in doc.getElementsByTagName("*") if e.hasAttributeNS(W,"id")]
    serial=max([int(x) for x in existing if x.isdecimal()]+[0])+1
    ids=set()
    date=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
    def wrap(p,kind):
        nonlocal serial
        e=doc.createElementNS(W,"w:"+kind)
        e.setAttributeNS(W,"w:id",str(serial));ids.add(str(serial));serial+=1
        e.setAttributeNS(W,"w:author","Academic editor");e.setAttributeNS(W,"w:date",date)
        p.appendChild(e)
        return e
    def add_run(parent,sample,text,deleted=False):
        if not text:return
        run=sample.cloneNode(False)
        for child in elements(sample):
            if child.localName=="rPr":run.appendChild(child.cloneNode(True))
        t=doc.createElementNS(W,"w:delText" if deleted else "w:t")
        t.setAttributeNS(XML,"xml:space","preserve");t.appendChild(doc.createTextNode(text));run.appendChild(t)
        parent.appendChild(run)
    edits={}
    for e in report["accepted"]:edits.setdefault(e["block"],[]).append(e)
    expected={}
    for block,(location,original,nodes,editable) in zip(inv["blocks"],rows):
        actions=sorted(edits.get(block["id"],[]),key=lambda e:e["start"])
        if not actions:continue
        if not editable:raise ValueError("tracked change intersects a protected paragraph")
        p=nodes[0].parentNode.parentNode
        spans=[];pos=0
        for node in nodes:
            val=node_text(node);spans.append((pos,pos+len(val),node.parentNode,val));pos+=len(val)
        for child in list(elements(p)):
            if child.localName=="r":p.removeChild(child)
        def part(dest,a,b,deleted=False):
            for left,right,r,val in spans:
                if right>a and left<b:add_run(dest,r,val[max(0,a-left):min(b,right)-left],deleted)
        cursor=0;revised=[]
        for e in actions:
            a,b=e["start"],e["end"]
            if original[a:b]!=e["before"] or a<cursor:raise ValueError("tracked span differs from source")
            part(p,cursor,a);revised.append(original[cursor:a])
            if b>a:part(wrap(p,"del"),a,b,True)
            if e["after"]:
                style=next((run for l,r,run,v in spans if l<=a<r),spans[-1][2])
                add_run(wrap(p,"ins"),style,e["after"])
            revised.append(e["after"]);cursor=b
        part(p,cursor,len(original));revised.append(original[cursor:])
        expected[location]=(original,"".join(revised))
    part_name="word/document.xml"
    output=io.BytesIO()
    with ZipFile(io.BytesIO(raw)) as src,ZipFile(output,"w") as dst:
        for item in src.infolist():
            dst.writestr(item,doc.toxml(encoding="utf8") if item.filename==part_name else src.read(item))
    blob=output.getvalue()
    with ZipFile(io.BytesIO(blob)) as saved:
        parsed=minidom.parseString(saved.read(part_name))
        for i,p in enumerate(parsed.getElementsByTagNameNS(W,"body")[0].getElementsByTagNameNS(W,"p"),1):
            key=f"word/document.xml#p{i}"
            if key in expected and (visible(p,ids,False),visible(p,ids,True))!=expected[key]:
                raise ValueError("accept/reject reconstruction failed at "+key)
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    temp=destination.with_suffix(".tracked.tmp")
    temp.write_bytes(blob);temp.replace(destination)
    return {"file":destination.name,"revisions":len(ids),"verified_paragraphs":len(expected),"sha256":hashlib.sha256(blob).hexdigest()}
