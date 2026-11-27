"""Opt-in HealthKit daily summaries; kept separate from reports and model context."""
import json
import secrets
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Column, Integer, String, Float, ForeignKey, Text, UniqueConstraint, select, update, delete

Metric = Literal['steps', 'activeEnergy', 'exerciseTime', 'heartRate', 'bodyMass', 'sleep']
METRICS = {
    'steps': ('步数', '步', 200000), 'activeEnergy': ('活动能量', '千卡', 20000),
    'exerciseTime': ('运动时长', '分钟', 1500), 'heartRate': ('心率', '次/分', 350),
    'bodyMass': ('体重', 'kg', 700), 'sleep': ('睡眠', '小时', 25),
}


class ConsentInput(BaseModel):
    scopes: list[Metric] = Field(min_length=1, max_length=6)
    consent: Literal[True]
    is_self: Literal[True]
    policy_version: Literal['2026-11-16', '2026-11-17']


class DailyInput(BaseModel):
    code: Metric
    day: date
    value: float = Field(ge=0, allow_inf_nan=False)


class SyncInput(BaseModel):
    consent_id: str = Field(min_length=20, max_length=64)
    window_start: date
    window_end: date
    timezone: str = Field(min_length=1, max_length=64)
    records: list[DailyInput] = Field(max_length=42)


def install_apple_health(app, Base, database, current_account, access, provider='apple'):
    """Keep providers in separate tables and consent domains; existing iOS data stays intact."""
    if provider not in ('apple', 'android'):
        raise ValueError('Unsupported health provider')
    prefix = f'/api/v1/members/{{member_id}}/{provider}-health'
    expected_policy = '2026-11-16' if provider == 'apple' else '2026-11-17'
    class Connection(Base):
        __module__ = f'{__name__}.{provider}'
        __tablename__ = f'{provider}_health_connection'
        account_id = Column(Integer, ForeignKey('account.id'), primary_key=True)
        member_id = Column(Integer, ForeignKey('member.id'), nullable=False)
        consent_id = Column(String(64), nullable=False)
        scopes = Column(Text, default='[]')
        consented_at = Column(String(40))
        policy_version = Column(String(20))
        last_synced_at = Column(String(40), nullable=True)
        timezone = Column(String(64), default='')
        window_end = Column(String(10), nullable=True)
        active = Column(Integer, default=1)

    class Daily(Base):
        __module__ = f'{__name__}.{provider}'
        __tablename__ = f'{provider}_health_daily'
        id = Column(Integer, primary_key=True)
        account_id = Column(Integer, ForeignKey('account.id'), nullable=False)
        member_id = Column(Integer, ForeignKey('member.id'), nullable=False)
        code = Column(String(24), nullable=False)
        day = Column(String(10), nullable=False)
        value = Column(Float, nullable=False)
        __table_args__ = (UniqueConstraint('account_id', 'member_id', 'code', 'day'),)

    def now():
        return datetime.now(timezone.utc).isoformat()

    def owner(db, account, member_id):
        member = access(db, account, member_id, 'write')
        if member.owner_id != account.id or member.relation != '本人':
            raise HTTPException(403, '请切换到由当前账号管理、关系为“本人”的档案，再连接自己的设备健康数据')
        return member

    def connection(db, account, member_id):
        row = db.get(Connection, account.id)
        return row if row and row.member_id == member_id else None

    @app.get(prefix)
    def overview(member_id: int, db=Depends(database), account=Depends(current_account)):
        member = access(db, account, member_id)
        row = connection(db, account, member_id)
        # HealthKit data is private to the importing account, even with family read grants.
        records = list(db.scalars(select(Daily).where(Daily.account_id == account.id, Daily.member_id == member_id).order_by(Daily.day)))
        return {
            'can_connect': member.owner_id == account.id and member.relation == '本人',
            'active': bool(row and row.active), 'scopes': json.loads(row.scopes) if row and row.active else [],
            'consent_id': row.consent_id if row and row.active else None,
            'last_synced_at': row.last_synced_at if row and row.active else None,
            'timezone': row.timezone if row and row.active else '',
            'window_end': row.window_end if row and row.active else None,
            'records': [{'code': r.code, 'day': r.day, 'value': r.value} for r in records],
        }

    @app.put(prefix)
    def consent(member_id: int, body: ConsentInput, db=Depends(database), account=Depends(current_account)):
        owner(db, account, member_id)
        if body.policy_version != expected_policy:
            raise HTTPException(422, '请重新阅读并确认当前平台的健康数据使用说明')
        row = db.get(Connection, account.id)
        if row and row.active and row.member_id != member_id:
            raise HTTPException(409, '该账号已连接另一份本人档案，请先在原档案停止同步')
        if not row:
            row = Connection(account_id=account.id)
            db.add(row)
        scopes = sorted(set(body.scopes))
        row.member_id = member_id
        row.scopes = json.dumps(scopes)
        row.consent_id = secrets.token_urlsafe(32)
        row.consented_at = now()
        row.policy_version = body.policy_version
        row.active = 1
        row.last_synced_at = None
        row.window_end = None
        db.execute(delete(Daily).where(Daily.account_id == account.id, ~Daily.code.in_(scopes)))
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise
        return overview(member_id, db, account)

    @app.post(prefix + '/sync')
    def sync(member_id: int, body: SyncInput, db=Depends(database), account=Depends(current_account)):
        owner(db, account, member_id)
        # Claim the consent row within the same transaction. Revocation and uploads serialize.
        claimed = db.execute(update(Connection).where(
            Connection.account_id == account.id, Connection.member_id == member_id,
            Connection.active == 1, Connection.consent_id == body.consent_id,
        ).values(last_synced_at=now()))
        if not claimed.rowcount:
            raise HTTPException(409, '同步许可已失效，请重新确认授权')
        row = connection(db, account, member_id)
        scopes = json.loads(row.scopes)
        utc_today = datetime.now(timezone.utc).date()
        if not 0 <= (body.window_end - body.window_start).days <= 6 or abs((body.window_end - utc_today).days) > 1:
            raise HTTPException(422, '仅接收设备当地最近七天的健康摘要')
        seen = set()
        for item in body.records:
            key = (item.code, item.day)
            if item.code not in scopes or not body.window_start <= item.day <= body.window_end or key in seen:
                raise HTTPException(422, '健康数据超出授权范围、日期范围或存在重复')
            if item.value > METRICS[item.code][2] or (item.code in ('heartRate', 'bodyMass') and item.value <= 0):
                raise HTTPException(422, '健康数据数值无效')
            seen.add(key)
        # Replace the queried window, so an empty/revoked HealthKit type never retains stale readings.
        db.execute(delete(Daily).where(Daily.account_id == account.id, Daily.member_id == member_id,
                                      Daily.day >= str(body.window_start), Daily.day <= str(body.window_end)))
        for item in body.records:
            db.add(Daily(account_id=account.id, member_id=member_id, code=item.code, day=str(item.day), value=item.value))
        db.execute(delete(Daily).where(Daily.account_id == account.id, Daily.day < str(body.window_start)))
        row.timezone = body.timezone
        row.window_end = str(body.window_end)
        db.commit()
        return overview(member_id, db, account)

    @app.delete(prefix)
    def disconnect(member_id: int, db=Depends(database), account=Depends(current_account)):
        # Owner can always revoke, including after changing the profile relation.
        member = access(db, account, member_id, 'write')
        if member.owner_id != account.id:
            raise HTTPException(403, '仅本人档案管理账号可停止同步')
        db.execute(update(Connection).where(Connection.account_id == account.id, Connection.member_id == member_id).values(active=0, consent_id='', scopes='[]', last_synced_at=None))
        db.execute(delete(Daily).where(Daily.account_id == account.id, Daily.member_id == member_id))
        db.commit()
        return {'ok': True}
