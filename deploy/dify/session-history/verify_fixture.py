"""Exercise the Dify HTTP routes against an EMPTY, disposable PostgreSQL fixture."""
import base64
import os
import secrets
import sys
from uuid import uuid4

import sqlalchemy as sa

from app_factory import create_app
from configs import dify_config
from core.db.session_factory import session_factory
from models.account import Account, Tenant
from services.account_service import RegisterService, TenantService


def new_id():
    return str(uuid4())


def check():
    if os.environ.get("LOCALMM_EMPTY_FIXTURE") != "1" or dify_config.DB_DATABASE != "localmm_history_fixture":
        sys.exit("This check requires its own new localmm_history_fixture database.")
    _, app = create_app()
    with app.app_context(), session_factory.create_session() as session:
        if session.scalar(sa.select(sa.func.count()).select_from(Account)):
            sys.exit("The fixture must have no existing accounts.")
        password = "Aa1!" + secrets.token_urlsafe(20)
        owner_email = "owner@example.com"
        editor_email = "editor@example.com"
        client = app.test_client()
        created = client.post("/console/api/setup", json={
            "name": "Fixture owner", "email": owner_email, "password": password,
            "language": "en-US",
        })
        assert created.status_code == 201, ("setup", created.status_code)
        owner = session.scalar(sa.select(Account).where(Account.email == owner_email))
        tenant = session.scalar(sa.select(Tenant))
        editor = RegisterService.register(email=editor_email, name="Fixture editor", password=password,
                                          create_workspace_required=False, is_setup=True, session=session)
        TenantService.create_tenant_member(tenant, editor, session, role="admin")
        session.commit()

        app_id, other_app = new_id(), new_id()
        os.environ["LOCALMM_APP_ID"] = app_id
        for key in (app_id, other_app):
            session.execute(sa.text("""
                INSERT INTO apps (id,tenant_id,name,mode,enable_site,enable_api)
                VALUES (:id,:tenant,'Fixture app','advanced-chat',false,false)
            """), {"id": key, "tenant": tenant.id})

        own, second, foreign, deleted, published, wrong_app = [new_id() for _ in range(6)]
        for key, account, app_key, is_deleted, invoke_from in (
            (own, owner.id, app_id, False, "debugger"), (second, owner.id, app_id, False, "debugger"),
            (foreign, editor.id, app_id, False, "debugger"), (deleted, owner.id, app_id, True, "debugger"),
            (published, owner.id, app_id, False, "web-app"), (wrong_app, owner.id, other_app, False, "debugger"),
        ):
            session.execute(sa.text("""
                INSERT INTO conversations (id,app_id,from_account_id,mode,name,inputs,status,from_source,invoke_from,is_deleted)
                VALUES (:id,:app,:owner,'advanced-chat','Saved draft','{}','normal','console',:invoke,:deleted)
            """), {"id": key, "app": app_key, "owner": account, "invoke": invoke_from, "deleted": is_deleted})

        message_ids = [new_id() for _ in range(3)]
        for index, account in enumerate((owner.id, owner.id, editor.id)):
            session.execute(sa.text("""
                INSERT INTO messages (id,app_id,conversation_id,inputs,query,message,message_unit_price,answer,
                    answer_unit_price,currency,from_source,from_account_id,invoke_from)
                VALUES (:id,:app,:conversation,'{}',:question,'{}',0,'Fixture answer',0,'USD','console',:owner,'debugger')
            """), {"id": message_ids[index], "app": app_id, "conversation": own,
                   "question": "Question " + str(index), "owner": account})
        session.commit()
        def fingerprint():
            return session.execute(sa.text("""
                SELECT id,read_at,read_account_id,updated_at FROM conversations ORDER BY id
            """)).all(), session.execute(sa.text("""
                SELECT id,query,answer,updated_at FROM messages ORDER BY id
            """)).all()
        before = fingerprint()

        prefix = f"/console/api/localmm/apps/{app_id}/conversations"
        assert client.get(prefix).status_code == 401

        def signed_in(email):
            user = app.test_client()
            body = {"email": email, "password": base64.b64encode(password.encode()).decode(),
                    "language": "en-US", "remember_me": False}
            with app.app_context():
                login = user.post("/console/api/login", json=body)
            assert login.status_code == 200 and login.json.get("result") == "success", ("login", login.status_code)
            csrf = user.get_cookie("csrf_token").value
            def read(path):
                # Each HTTP request has its own Flask account/CSRF context in the server.
                with app.app_context():
                    return user.get(path, headers={"X-CSRF-Token": csrf})
            return read

        a, b = signed_in(owner_email), signed_in(editor_email)
        def collect(read, path):
            result = []
            next_path = path + "?limit=1"
            while next_path:
                page = read(next_path)
                assert page.status_code == 200, ("read page", page.status_code, page.json.get("code"))
                assert "no-store" in page.headers["Cache-Control"]
                result.extend(page.json["records"])
                cursor = page.json["next_cursor"]
                next_path = path + "?limit=1&cursor=" + cursor if cursor else None
                assert len(result) <= 2
            return result

        saved = collect(a, prefix)
        assert {row["id"] for row in saved} == {own, second}
        assert all(set(row) == {"id", "created_at", "name"} for row in saved)
        detail = f"{prefix}/{own}/messages"
        originals = collect(a, detail)
        assert {row["id"] for row in originals} == set(message_ids[:2])
        assert all(set(row) == {"id", "created_at", "query", "answer"} for row in originals)
        assert [row["id"] for row in collect(b, prefix)] == [foreign]
        for key in (foreign, deleted, published, wrong_app, new_id()):
            assert a(f"{prefix}/{key}/messages").status_code == 404
        assert b(detail).status_code == 404
        assert a(prefix + "?cursor=" + foreign).status_code == 404
        assert a(detail + "?cursor=" + message_ids[-1]).status_code == 404
        assert a(prefix.replace(app_id, other_app)).status_code == 404
        assert a(prefix + "?owner_id=" + editor.id).status_code == 400
        assert a(prefix + "?limit=101").status_code == 400
        assert fingerprint() == before
        print("PASS: genuine Dify login for two same-workspace accounts, list/detail pagination, "
              "account/app/deletion/source/cursor boundaries, unchanged conversation and message rows.")


if __name__ == "__main__":
    check()
