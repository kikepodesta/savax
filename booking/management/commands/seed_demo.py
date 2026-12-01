from datetime import time

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import (
    BaseRule,
    Company,
    Country,
    CustomUser,
    Modality,
    PaymentPolicy,
    Plan,
    PlanName,
    Service,
    VerticalType,
    Worker,
    WorkerRole,
)


class Command(BaseCommand):
    help = "Create a demo company (slug 'demo') with services, schedule and an owner login."

    def add_arguments(self, parser):
        parser.add_argument("--email", default="demo@savax.app")
        parser.add_argument("--password", default="demo1234")

    @transaction.atomic
    def handle(self, *args, email, password, **opts):
        plan, _ = Plan.objects.get_or_create(name=PlanName.PROFESSIONAL)
        company, created = Company.objects.get_or_create(
            slug="demo",
            defaults={"business_name": "Centro Demo Bienestar", "vertical_type": VerticalType.WELLNESS, "plan": plan},
        )
        user = CustomUser.objects.filter(email=email).first()
        if user is None:
            user = CustomUser.objects.create_user(email=email, password=password, first_name="Demo")
        Worker.objects.get_or_create(
            company=company, user=user, defaults={"name": "Laura (demo)", "role": WorkerRole.OWNER}
        )
        if created:
            for dow in range(0, 6):
                BaseRule.objects.create(company=company, day_of_week=dow, start_time=time(9), end_time=time(14))
                BaseRule.objects.create(company=company, day_of_week=dow, start_time=time(16), end_time=time(20))
            Service.objects.create(
                company=company,
                name="Masaje relajante 60'",
                duration_mins=60,
                buffer_mins=15,
                price_amount=6000,
                payment_policy=PaymentPolicy.FREE,
                allowed_modalities=[Modality.IN_PERSON],
            )
            Service.objects.create(
                company=company,
                name="Osteopatía",
                duration_mins=45,
                buffer_mins=15,
                price_amount=5500,
                payment_policy=PaymentPolicy.DEPOSIT,
                deposit_amount=1500,
                allowed_modalities=[Modality.IN_PERSON],
            )
            Service.objects.create(
                company=company,
                name="Consulta online",
                duration_mins=30,
                price_amount=4000,
                payment_policy=PaymentPolicy.FULL_PREPAY,
                allowed_modalities=[Modality.ONLINE, Modality.PHONE],
            )
        self.stdout.write(self.style.SUCCESS(f"Demo company '/{company.slug}/' ready. Panel login: {email}"))
        self._seed_argentina(plan, password)

    def _seed_argentina(self, plan, password):
        email = "demo-ar@savax.app"
        company, created = Company.objects.get_or_create(
            slug="demo-ar",
            defaults={
                "business_name": "Estudio Demo Palermo",
                "vertical_type": VerticalType.BEAUTY,
                "plan": plan,
                "country": Country.AR,
                "timezone": "America/Argentina/Buenos_Aires",
            },
        )
        user = CustomUser.objects.filter(email=email).first()
        if user is None:
            user = CustomUser.objects.create_user(email=email, password=password, first_name="Demo AR")
        Worker.objects.get_or_create(
            company=company, user=user, defaults={"name": "Sofía (demo)", "role": WorkerRole.OWNER}
        )
        if created:
            for dow in range(0, 6):
                BaseRule.objects.create(company=company, day_of_week=dow, start_time=time(10), end_time=time(19))
            for name, mins, price, policy, deposit in [
                ("Corte y peinado", 45, 2500000, PaymentPolicy.DEPOSIT, 500000),
                ("Coloración completa", 120, 6000000, PaymentPolicy.FULL_PREPAY, 0),
                ("Manicura", 30, 1200000, PaymentPolicy.FREE, 0),
            ]:
                Service.objects.create(
                    company=company,
                    name=name,
                    duration_mins=mins,
                    price_amount=price,
                    currency=company.currency,
                    payment_policy=policy,
                    deposit_amount=deposit,
                    allowed_modalities=[Modality.IN_PERSON],
                )
        self.stdout.write(
            self.style.SUCCESS(f"Demo company '/{company.slug}/' (Argentina) ready. Panel login: {email}")
        )
