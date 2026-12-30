"""Phase 4 memory intelligence: relevance search, related memories, duplicates."""


def add(client, headers, title, content="", **kw):
    r = client.post("/api/memories", json={"title": title, "content": content, **kw}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_search_ranks_relevant_items_across_sources(client, auth_headers):
    add(client, auth_headers, "Docker deployment notes", "Use multi-stage builds for the FastAPI image", tags=["devops"])
    add(client, auth_headers, "Grocery list", "milk eggs bread")
    client.post("/api/projects", json={"title": "Deployment dashboard", "description": "Track docker deploys"},
                headers=auth_headers)
    body = client.get("/api/agent/memory/search?q=docker deployment", headers=auth_headers).json()
    sources = [(i["source"], i["title"]) for i in body["items"]]
    assert ("memory", "Docker deployment notes") in sources and ("project", "Deployment dashboard") in sources
    assert all(i["title"] != "Grocery list" for i in body["items"])
    assert body["items"][0]["score"] >= body["items"][-1]["score"]


def test_search_is_user_scoped_and_validated(client, auth_headers, other_headers):
    add(client, other_headers, "Secret plan", "private strategy document")
    assert client.get("/api/agent/memory/search?q=strategy", headers=auth_headers).json()["items"] == []
    assert client.get("/api/agent/memory/search?q=", headers=auth_headers).status_code == 422
    assert client.get("/api/agent/memory/search?q=%20%20", headers=auth_headers).status_code == 422


def test_related_memories_connect_by_tags_and_vocabulary(client, auth_headers, other_headers):
    a = add(client, auth_headers, "React hooks guide", "useEffect and useState patterns for components", tags=["react"])
    b = add(client, auth_headers, "React performance", "memoize components to avoid extra renders", tags=["react"])
    add(client, auth_headers, "Cooking", "boil pasta for ten minutes")
    related = client.get(f"/api/agent/memory/{a['id']}/related", headers=auth_headers).json()["items"]
    assert [r["id"] for r in related] == [b["id"]] and related[0]["shared_tags"] == ["react"]
    assert client.get(f"/api/agent/memory/{a['id']}/related", headers=other_headers).status_code == 404


def test_duplicate_detection_groups_and_keeps_oldest(client, auth_headers):
    text = "Never commit keys; use env vars and rotate quarterly"
    first = add(client, auth_headers, "API keys policy", text)
    dup = add(client, auth_headers, "API Keys Policy", text)  # same title ignoring case
    near = add(client, auth_headers, "API keys policy", text + " today")  # one extra word
    similar_only = add(client, auth_headers, "Key policy", text + " always")  # related, but not a duplicate
    add(client, auth_headers, "Unrelated", "completely different words appear here")
    body = client.get("/api/agent/memory/duplicates", headers=auth_headers).json()
    assert len(body["groups"]) == 1 and body["groups"][0]["keep"]["id"] == first["id"]
    found = {d["id"] for d in body["groups"][0]["duplicates"]}
    assert found == {dup["id"], near["id"]}
    assert similar_only["id"] not in found, "deletion candidates must be conservative"
    assert body["total_duplicates"] == 2


def test_user_can_delete_duplicates_with_existing_memory_api(client, auth_headers):
    add(client, auth_headers, "Same", "identical content for both entries here")
    dup = add(client, auth_headers, "Same", "identical content for both entries here")
    assert client.delete(f"/api/memories/{dup['id']}", headers=auth_headers).status_code == 200
    assert client.get("/api/agent/memory/duplicates", headers=auth_headers).json()["groups"] == []
