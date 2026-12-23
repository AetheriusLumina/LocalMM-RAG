"""Read saved LocalMM draft conversations through the signed-in Dify account."""
import os
from uuid import UUID

import sqlalchemy as sa
from flask import abort, request
from flask_restx import Resource
from sqlalchemy.orm import Session

from controllers.common.rbac import PlainApp, RBACCheck
from controllers.common.session import with_session
from controllers.console import console_ns
from controllers.console.app.wraps import get_app_model
from controllers.console.wraps import (
    RBACPermission, account_initialization_required, edit_permission_required,
    rbac_permission_required, setup_required, with_current_user,
)
from core.app.entities.app_invoke_entities import InvokeFrom
from libs.login import login_required
from libs.token import is_admin_api_key_request
from models import Conversation, Message
from models.account import Account
from models.enums import ConversationFromSource
from models.model import App, AppMode


def history_page(session, app_id, account_id, conversation_id, cursor, limit):
    """Use immutable creation time plus id for repeatable keyset pagination."""
    owned = (
        Conversation.app_id == app_id,
        Conversation.mode == AppMode.ADVANCED_CHAT,
        Conversation.invoke_from == InvokeFrom.DEBUGGER,
        Conversation.from_source == ConversationFromSource.CONSOLE,
        Conversation.from_account_id == account_id,
        Conversation.is_deleted.is_(False),
    )
    if conversation_id:
        owned = (*owned, Conversation.id == conversation_id)
        if not session.scalar(sa.select(Conversation.id).where(*owned)):
            abort(404)
        model = Message
        query = (
            sa.select(Message.id, Message.created_at, Message.query, Message.answer)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                *owned, Message.app_id == app_id, Message.from_account_id == account_id,
                Message.from_source == ConversationFromSource.CONSOLE,
                Message.invoke_from == InvokeFrom.DEBUGGER,
            )
        )
    else:
        model = Conversation
        query = sa.select(Conversation.id, Conversation.created_at, Conversation.name).where(*owned)

    if cursor:
        anchor = session.execute(
            query.with_only_columns(model.created_at, model.id, maintain_column_froms=True)
            .where(model.id == cursor)
        ).one_or_none()
        if anchor is None:
            abort(404)
        if conversation_id:
            after_time = model.created_at > anchor.created_at
            after_id = model.id > anchor.id
        else:
            after_time = model.created_at < anchor.created_at
            after_id = model.id < anchor.id
        query = query.where(sa.or_(after_time, sa.and_(model.created_at == anchor.created_at, after_id)))
    order = model.created_at.asc if conversation_id else model.created_at.desc
    tie = model.id.asc if conversation_id else model.id.desc
    rows = session.execute(query.order_by(order(), tie()).limit(limit + 1)).mappings().all()
    records = [
        {**row, "created_at": row["created_at"].isoformat() + "Z"} for row in rows[:limit]
    ]
    return {"records": records, "next_cursor": str(records[-1]["id"]) if len(rows) > limit else None}


@console_ns.route("/localmm/apps/<uuid:app_id>/conversations")
@console_ns.route("/localmm/apps/<uuid:app_id>/conversations/<uuid:conversation_id>/messages")
class History(Resource):
    @setup_required
    @login_required
    @account_initialization_required
    @edit_permission_required
    @with_current_user
    @rbac_permission_required(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()))
    @with_session(write=False)
    @get_app_model(mode=AppMode.ADVANCED_CHAT)
    def get(self, session: Session, current_user: Account, app_model: App, conversation_id: UUID | None = None):
        if is_admin_api_key_request(request) or str(app_model.id) != os.environ.get("LOCALMM_APP_ID"):
            abort(404)
        if set(request.args) - {"cursor", "limit"} or any(len(v) != 1 for _, v in request.args.lists()):
            abort(400)
        try:
            cursor = str(UUID(request.args["cursor"])) if "cursor" in request.args else None
            limit = int(request.args.get("limit", "20"))
        except (ValueError, TypeError):
            abort(400)
        if not 1 <= limit <= 100:
            abort(400)
        data = history_page(session, app_model.id, current_user.id, str(conversation_id) if conversation_id else None, cursor, limit)
        return data, 200, {"Cache-Control": "private, no-store", "Vary": "Cookie"}
