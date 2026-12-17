from tests.conftest import learner, login


async def test_magic_link_login_creates_trial_family(client):
    me = await login(client)
    assert me["user"]["role"] == "parent"
    assert me["family"]["status"] == "trial"
    assert me["family"]["trial_ends_at"]
    assert (await client.get("/v1/me")).json()["user"]["email"] == "me@example.com"


async def test_link_works_once(client):
    await client.post("/v1/auth/magic-link", json={"email": "a@example.com"})
    token = client.sent_links["a@example.com"].split("token=")[1]
    assert (await client.post("/v1/auth/verify", json={"token": token})).status_code == 200
    r = await client.post("/v1/auth/verify", json={"token": token})
    assert r.status_code == 400 and r.json()["detail"] == "link_used_or_invalid"


async def test_link_rate_limit(client):
    for _ in range(5):
        assert (await client.post("/v1/auth/magic-link", json={"email": "b@example.com"})).status_code == 200
    assert (await client.post("/v1/auth/magic-link", json={"email": "b@example.com"})).status_code == 429


async def test_not_logged_in(client):
    assert (await client.get("/v1/me")).status_code == 401


async def test_profiles_and_logout(client):
    await login(client)
    profile = await learner(client)
    me = (await client.get("/v1/me")).json()
    assert me["active_profile_id"] == profile["id"]
    assert me["profiles"][0]["display_name"] == "Minh"
    assert (await client.post("/v1/auth/logout")).status_code == 200
    assert (await client.get("/v1/me")).status_code == 401


async def test_cannot_activate_other_family_profile(client):
    await login(client, "one@example.com")
    profile = await learner(client)
    await client.post("/v1/auth/logout")
    await login(client, "two@example.com")
    assert (await client.post(f"/v1/profiles/{profile['id']}/activate")).status_code == 404


async def test_admin_role(client):
    await login(client)
    assert (await client.get("/v1/admin/overview")).status_code == 403
    await client.post("/v1/auth/logout")
    me = await login(client, "admin@example.com")
    assert me["user"]["role"] == "admin"
    r = await client.get("/v1/admin/overview")
    assert r.status_code == 200 and r.json()["families"] == 2
