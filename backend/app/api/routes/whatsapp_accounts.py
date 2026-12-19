from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.crypto import encrypt_token
from backend.app.core.tenant import get_tenant_id
from backend.app.models.messaging import WhatsAppAccount

router = APIRouter()


class WhatsAppAccountIn(BaseModel):
    phone_number_id: str = Field(min_length=1, max_length=64)
    access_token: str = Field(min_length=1)
    waba_id: str = ""
    display_phone: str = ""
    business_name: str = ""
    default_template: str = ""
    template_lang: str = "en_US"
    template_use_body_param: bool = False


def _account_out(a: WhatsAppAccount) -> dict:
    return {
        "id": a.id,
        "tenantId": a.tenant_id,
        "phoneNumberId": a.phone_number_id,
        "wabaId": a.waba_id,
        "displayPhone": a.display_phone,
        "businessName": a.business_name,
        "defaultTemplate": a.default_template,
        "templateLang": a.template_lang,
        "templateUseBodyParam": a.template_use_body_param,
        "hasToken": bool(a.access_token),
        "active": a.active,
    }


@router.get("/whatsapp/accounts")
def list_whatsapp_accounts(
    tenant_id: str = Depends(get_tenant_id),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(WhatsAppAccount)
        .where(WhatsAppAccount.tenant_id == tenant_id)
        .order_by(WhatsAppAccount.created_at.desc())
    ).all()
    return [_account_out(a) for a in rows]


@router.post("/whatsapp/accounts")
def connect_whatsapp_account(
    data: WhatsAppAccountIn,
    tenant_id: str = Depends(get_tenant_id),
    db: Session = Depends(get_db),
):
    existing = db.scalar(
        select(WhatsAppAccount).where(WhatsAppAccount.phone_number_id == data.phone_number_id.strip())
    )
    if existing is not None:
        if existing.tenant_id != tenant_id:
            raise HTTPException(status_code=409, detail="This WhatsApp phone_number_id is already connected to another tenant")
        existing.access_token = encrypt_token(data.access_token)
        existing.waba_id = data.waba_id.strip()
        existing.display_phone = data.display_phone.strip()
        existing.business_name = data.business_name.strip()
        existing.default_template = data.default_template.strip()
        existing.template_lang = data.template_lang.strip() or "en_US"
        existing.template_use_body_param = data.template_use_body_param
        existing.active = True
        db.commit()
        db.refresh(existing)
        return _account_out(existing)

    acc = WhatsAppAccount(
        tenant_id=tenant_id,
        phone_number_id=data.phone_number_id.strip(),
        access_token=encrypt_token(data.access_token),
        waba_id=data.waba_id.strip(),
        display_phone=data.display_phone.strip(),
        business_name=data.business_name.strip(),
        default_template=data.default_template.strip(),
        template_lang=data.template_lang.strip() or "en_US",
        template_use_body_param=data.template_use_body_param,
        active=True,
    )
    db.add(acc)
    db.commit()
    db.refresh(acc)
    return _account_out(acc)


@router.delete("/whatsapp/accounts/{account_id}")
def disconnect_whatsapp_account(
    account_id: str,
    tenant_id: str = Depends(get_tenant_id),
    db: Session = Depends(get_db),
):
    acc = db.get(WhatsAppAccount, account_id)
    if acc is None or acc.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="WhatsApp account not found")
    db.delete(acc)
    db.commit()
    return {"ok": True}
