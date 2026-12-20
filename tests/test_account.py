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


APP = {"X-Hoccung-Client": "app"}


async def test_register_and_password_login(client):
    r = await client.post("/v1/auth/register", json={"email": "Pw@Example.com", "password": "matkhau123"})
    assert r.status_code == 201, r.text
    me = r.json()
    assert me["family"]["status"] == "trial" and me["user"]["has_password"]
    assert "token" not in me  # the web gets a cookie, never the token
    await client.post("/v1/auth/logout")

    r = await client.post("/v1/auth/login", json={"email": "pw@example.com", "password": "sai-mat-khau"})
    assert r.status_code == 400 and r.json()["detail"] == "wrong_email_or_password"
    r = await client.post("/v1/auth/login", json={"email": "pw@example.com", "password": "matkhau123"})
    assert r.status_code == 200 and r.json()["user"]["email"] == "pw@example.com"


async def test_register_taken_and_short_password(client):
    await login(client, "taken@example.com")
    r = await client.post("/v1/auth/register", json={"email": "taken@example.com", "password": "matkhau123"})
    assert r.status_code == 409 and r.json()["detail"] == "email_taken"
    r = await client.post("/v1/auth/register", json={"email": "new@example.com", "password": "short"})
    assert r.status_code == 422


async def test_link_account_sets_then_changes_password(client):
    me = await login(client, "link@example.com")
    assert me["user"]["has_password"] is False
    # no password yet: password login fails like any wrong password
    assert (await client.post("/v1/auth/password", json={"password": "matkhau123"})).status_code == 200
    r = await client.post("/v1/auth/password", json={"password": "matkhau456", "current_password": "sai"})
    assert r.status_code == 400 and r.json()["detail"] == "wrong_current_password"
    r = await client.post(
        "/v1/auth/password", json={"password": "matkhau456", "current_password": "matkhau123"}
    )
    assert r.status_code == 200
    await client.post("/v1/auth/logout")
    r = await client.post("/v1/auth/login", json={"email": "link@example.com", "password": "matkhau456"})
    assert r.status_code == 200


async def test_app_gets_bearer_token(client):
    r = await client.post(
        "/v1/auth/register", json={"email": "ipad@example.com", "password": "matkhau123"}, headers=APP
    )
    token = r.json()["token"]
    client.cookies.clear()
    assert (await client.get("/v1/me")).status_code == 401
    bearer = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/v1/me", headers=bearer)).json()["user"]["email"] == "ipad@example.com"
    assert (await client.post("/v1/auth/logout", headers=bearer)).status_code == 200
    assert (await client.get("/v1/me", headers=bearer)).status_code == 401


async def test_app_link_and_verify(client):
    await client.post("/v1/auth/magic-link", json={"email": "applink@example.com", "app": True})
    link = client.sent_links["applink@example.com"]
    assert link.endswith("&app=1")
    token = link.split("token=")[1].split("&")[0]
    r = await client.post("/v1/auth/verify", json={"token": token}, headers=APP)
    assert r.status_code == 200 and r.json()["token"]


async def test_password_login_throttled(client):
    await client.post("/v1/auth/register", json={"email": "slow@example.com", "password": "matkhau123"})
    for _ in range(10):
        await client.post("/v1/auth/login", json={"email": "slow@example.com", "password": "sai"})
    r = await client.post("/v1/auth/login", json={"email": "slow@example.com", "password": "matkhau123"})
    assert r.status_code == 429 and r.json()["detail"] == "too_many_attempts"
