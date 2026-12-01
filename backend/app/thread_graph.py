"""Render a narrative and its exact supporting sources as a connected board."""
from uuid import NAMESPACE_URL, uuid4, uuid5

from .thread import BoardContent, Connection, FilingReference, Pin


def narrative_graph(narrative, sources, verification=None):
    root = Pin(id=uuid4(), kind="note", title=narrative["title"][:180],
               body=narrative["summary"][:6000], x=330, y=20)
    pins, links, by_source = [root], [], {}
    for index, source in enumerate(sources):
        reference = source.get("filing")
        date_basis = source.get("date_basis") if source.get("event_date") else (
            "Reported trade date" if reference else "Publication date" if source.get("published") else "Undated source")
        pin = Pin(id=uuid4(), kind="filing" if reference else "article",
                  title=source["title"][:180], body=source.get("excerpt", "")[:6000],
                  url=source["url"], source=(source.get("publisher", "") + " · " + (date_basis or "Recorded event date"))[:240],
                  date=(source.get("event_date") or source.get("published") or "")[:10] or None,
                  filing=FilingReference(**reference) if reference else None,
                  x=630, y=220 + index * 210)
        pins.append(pin)
        source["pin_id"] = str(pin.id)
        by_source[source["id"]] = pin
    used = set()
    for index, claim in enumerate(narrative["claims"]):
        cited = [by_source[key] for key in claim["sources"] if key in by_source]
        if not cited:
            continue
        pin = Pin(id=uuid4(), kind="note", title=claim["text"][:180], body=claim["text"][:6000],
                  date=claim.get("date"), source="Interpretation" if claim.get("kind") == "inference" else "Cited finding",
                  x=300, y=220 + index * 240)
        pins.append(pin)
        claim["pin_id"] = str(pin.id)
        inference = claim.get("kind") == "inference"
        links.append(Connection(id=uuid4(), source=root.id, target=pin.id,
                                type="interpretation" if inference else "finding", sources=claim["sources"],
                                relationship="relates" if inference else "supports",
                                note="Interpretation offered for verification." if inference else
                                     "This sourced finding forms part of the case account."))
        for evidence in cited:
            used.add(str(evidence.id))
            links.append(Connection(id=uuid4(), source=pin.id, target=evidence.id,
                                    type="citation", sources=[source["id"] for source in sources if source["pin_id"] == str(evidence.id)],
                                    relationship="relates" if inference else "supports",
                                    confidence="tentative" if inference else "strong",
                                    note="Excerpt used in the linked interpretation." if inference else
                                         "This original source supports the linked finding."))
    for source in sources:
        pin = by_source[source["id"]]
        if str(pin.id) in used:
            continue
        links.append(Connection(id=uuid4(), source=root.id, target=pin.id, relationship="relates",
                                type="lead" if source["kind"] in {"News headline", "Search result", "Background"} else "context",
                                sources=[source["id"]],
                                note="Unverified discovery lead" if source["kind"] in {"News headline", "Search result", "Background"}
                                else "Additional context retained for source review."))
    entities = {}
    entity_sources = {}
    from .thread_verification import TRADE_ROW, case_member_keys, source_excerpt
    trades = [(source, match.groupdict()) for source in sources
              if source.get("filing") and (match := TRADE_ROW.match(source_excerpt(source)))]
    members = case_member_keys(trades)
    aliases = {source["identity"]["member_key"]: members[source["id"]]
               for source, _ in trades if (source.get("identity") or {}).get("member_key")}
    for source in sources:
        for entity in source.get("entities", []):
            identifier = aliases.get(entity.get("id"), entity.get("id"))
            if not identifier or not entity.get("name"):
                continue
            entity_sources.setdefault(identifier, []).append(source["id"])
            if identifier not in entities and len(entities) < 40:
                pin = Pin(id=uuid5(NAMESPACE_URL, identifier), kind="note", title=entity["name"][:180],
                          body=entity["name"], source=entity.get("kind", "Named entity")[:240],
                          x=10, y=220 + len(entities) * 185)
                entities[identifier] = pin
                pins.append(pin)
    for identifier, pin in entities.items():
        links.append(Connection(id=uuid4(), source=root.id, target=pin.id, relationship="relates",
                                type="entity", sources=list(dict.fromkeys(entity_sources[identifier])),
                                note="Named entity identified in the cited source records."))
    domain_links = {}
    for source in sources:
        for relation in source.get("relationships", []):
            origin = entities.get(aliases.get(relation.get("from_id"), relation.get("from_id")))
            target = entities.get(aliases.get(relation.get("to_id"), relation.get("to_id")))
            if not origin or not target or origin.id == target.id:
                continue
            key = frozenset((origin.id, target.id))
            if key in domain_links:
                domain_links[key].sources = list(dict.fromkeys([*domain_links[key].sources, source["id"]]))
                continue
            link = Connection(id=uuid4(), source=origin.id, target=target.id, relationship="relates",
                              type=relation.get("type", "documented-relationship"), sources=[source["id"]],
                              note=relation.get("note", "Relationship recorded in the cited document.")[:240])
            domain_links[key] = link
    links.extend(domain_links.values())
    for group, relation_type in (("contradictions", "disagreement"), ("corrections", "correction")):
        for index, check in enumerate((verification or {}).get(group, [])[:4]):
            text = check.get("text") or check.get("finding") or ""
            citations = [key for key in check.get("sources", []) if key in by_source]
            if not text or not citations:
                continue
            pin = Pin(id=uuid4(), kind="note", title=text[:180], body=text[:6000],
                      source="Evidence review", x=300, y=2400 + index * 210)
            pins.append(pin)
            check["pin_id"] = str(pin.id)
            links.append(Connection(id=uuid4(), source=root.id, target=pin.id, relationship="challenges",
                                    type=relation_type, sources=citations, note=text[:240]))
            for key in citations:
                links.append(Connection(id=uuid4(), source=pin.id, target=by_source[key].id, relationship="challenges",
                                        type=relation_type, sources=[key], note="Source evidence for the recorded conflict or revision."))
    for index, alternative in enumerate(narrative.get("alternatives", [])[:3]):
        text = alternative if isinstance(alternative, str) else alternative.get("question", "") + " " + alternative.get("test", "")
        if not text:
            continue
        pin = Pin(id=uuid4(), kind="hypothesis", title=text[:180], body=text[:6000],
                  x=20, y=220 + len(entities) * 185 + index * 240)
        pins.append(pin)
        links.append(Connection(id=uuid4(), source=root.id, target=pin.id, relationship="challenges",
                                type="alternative",
                                note="Alternative explanation to evaluate against the sourced account."))
    board = BoardContent(title=narrative["title"][:180], pins=pins, connections=links)
    return board
