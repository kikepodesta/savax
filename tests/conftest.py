from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from core.models import (
    BaseRule,
    Company,
    Modality,
    PaymentPolicy,
    PaymentProvider,
    Plan,
    PlanName,
    ProviderType,
    Service,
    VerticalType,
    Worker,
    WorkerRole,
)

MADRID = ZoneInfo("Europe/Madrid")


@pytest.fixture(autouse=True)
def _eager_celery(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.CELERY_TASK_EAGER_PROPAGATES = True


@pytest.fixture
def plan(db):
    return Plan.objects.create(name=PlanName.PROFESSIONAL)


def make_company(plan, slug="zen", vertical=VerticalType.WELLNESS):
    company = Company.objects.create(business_name=f"Centro {slug}", slug=slug, vertical_type=vertical, plan=plan)
    for dow in range(7):
        BaseRule.objects.create(company=company, day_of_week=dow, start_time=time(9), end_time=time(18))
    return company


@pytest.fixture
def company(plan):
    return make_company(plan)


@pytest.fixture
def worker(company):
    return Worker.objects.create(company=company, name="Ana", role=WorkerRole.OWNER)


def make_service(company, policy=PaymentPolicy.FREE, **kwargs):
    defaults = {
        "name": f"Servicio {policy}",
        "duration_mins": 60,
        "buffer_mins": 15,
        "price_amount": 6000,
        "payment_policy": policy,
        "deposit_amount": 1500 if policy == PaymentPolicy.DEPOSIT else 0,
        "allowed_modalities": [Modality.IN_PERSON],
    }
    defaults.update(kwargs)
    return Service.objects.create(company=company, **defaults)


@pytest.fixture
def free_service(company):
    return make_service(company)


@pytest.fixture
def paid_service(company):
    return make_service(company, PaymentPolicy.FULL_PREPAY)


def enable_payments(company):
    return PaymentProvider.objects.create(
        company=company,
        provider_type=ProviderType.STRIPE_CONNECT,
        credentials={},
        extra_data={"stripe_account_id": "acct_test", "charges_enabled": True},
    )


@pytest.fixture
def provider(company):
    return enable_payments(company)


@pytest.fixture
def target_day():
    return (timezone.now().astimezone(MADRID) + timedelta(days=2)).date()


def at(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), tzinfo=MADRID)
