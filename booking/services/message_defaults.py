"""Built-in copy for MessageTemplate. Seeded into the DB by a migration and used as last-resort fallback."""

from core.models import MessageChannel, MessageKey

BUTTON = (
    '<table role="presentation" cellspacing="0" cellpadding="0" style="margin:28px 0"><tr>'
    '<td style="border-radius:999px;background:#0f5ca1">'
    '<a href="{{ action_url }}" style="display:inline-block;padding:13px 26px;font-weight:600;color:#ffffff;'
    'text-decoration:none;border-radius:999px">%s</a></td></tr></table>'
)

E, W = MessageChannel.EMAIL, MessageChannel.WHATSAPP

# (key, channel, country, language) -> fields
DEFAULTS: dict[tuple[str, str, str, str], dict[str, str]] = {
    (MessageKey.PASSWORD_RESET, E, "", ""): {
        "subject": "Restablece tu contraseña de SAVAX",
        "preheader": "Usa este enlace para crear una contraseña nueva.",
        "body_html": (
            "<h1>Restablece tu contraseña</h1>"
            "<p>Hola {{ user_name }}:</p>"
            "<p>Recibimos una solicitud para restablecer la contraseña de tu cuenta de SAVAX"
            "{% if business_name %} de <strong>{{ business_name }}</strong>{% endif %}.</p>"
            + BUTTON
            % "Crear nueva contraseña"
            + "<p>El enlace es válido durante {{ valid_hours }} horas y solo puede usarse una vez.</p>"
            '<p class="muted">Si no fuiste tú, ignora este mensaje: tu contraseña no cambiará.</p>'
        ),
        "body_text": (
            "Hola {{ user_name }}:\n\nRecibimos una solicitud para restablecer tu contraseña de SAVAX.\n"
            "Crea una nueva aquí (válido {{ valid_hours }} h, un solo uso):\n{{ action_url }}\n\n"
            "Si no fuiste tú, ignora este mensaje."
        ),
    },
    (MessageKey.PASSWORD_RESET, E, "AR", ""): {
        "subject": "Restablecé tu contraseña de SAVAX",
        "preheader": "Usá este enlace para crear una contraseña nueva.",
        "body_html": (
            "<h1>Restablecé tu contraseña</h1>"
            "<p>Hola {{ user_name }}:</p>"
            "<p>Recibimos un pedido para restablecer la contraseña de tu cuenta de SAVAX"
            "{% if business_name %} de <strong>{{ business_name }}</strong>{% endif %}.</p>"
            + BUTTON
            % "Crear nueva contraseña"
            + "<p>El enlace vale por {{ valid_hours }} horas y se puede usar una sola vez.</p>"
            '<p class="muted">Si no fuiste vos, ignorá este mensaje: tu contraseña no va a cambiar.</p>'
        ),
        "body_text": (
            "Hola {{ user_name }}:\n\nRecibimos un pedido para restablecer tu contraseña de SAVAX.\n"
            "Creá una nueva acá (vale {{ valid_hours }} h, un solo uso):\n{{ action_url }}\n\n"
            "Si no fuiste vos, ignorá este mensaje."
        ),
    },
    (MessageKey.PASSWORD_RESET, E, "", "en"): {
        "subject": "Reset your SAVAX password",
        "preheader": "Use this link to create a new password.",
        "body_html": (
            "<h1>Reset your password</h1>"
            "<p>Hi {{ user_name }},</p>"
            "<p>We received a request to reset the password of your SAVAX account"
            "{% if business_name %} for <strong>{{ business_name }}</strong>{% endif %}.</p>"
            + BUTTON
            % "Create new password"
            + "<p>The link is valid for {{ valid_hours }} hours and can only be used once.</p>"
            "<p class=\"muted\">If this wasn't you, ignore this email: your password won't change.</p>"
        ),
        "body_text": (
            "Hi {{ user_name }},\n\nWe received a request to reset your SAVAX password.\n"
            "Create a new one here (valid {{ valid_hours }} h, single use):\n{{ action_url }}\n\n"
            "If this wasn't you, ignore this email."
        ),
    },
    (MessageKey.PASSWORD_CHANGED, E, "", ""): {
        "subject": "Tu contraseña de SAVAX se ha cambiado",
        "preheader": "Aviso de seguridad de tu cuenta.",
        "body_html": (
            "<h1>Contraseña actualizada</h1>"
            "<p>Hola {{ user_name }}:</p>"
            "<p>La contraseña de tu cuenta de SAVAX se cambió el {{ changed_at }}.</p>"
            "<p>Si fuiste tú, no tienes que hacer nada. Si no reconoces este cambio, "
            "restablece tu contraseña ahora mismo:</p>" + BUTTON % "Restablecer contraseña"
        ),
        "body_text": (
            "Hola {{ user_name }}:\n\nLa contraseña de tu cuenta de SAVAX se cambió el {{ changed_at }}.\n"
            "Si no reconoces este cambio, restablécela aquí: {{ action_url }}"
        ),
    },
    (MessageKey.PASSWORD_CHANGED, E, "AR", ""): {
        "subject": "Se cambió tu contraseña de SAVAX",
        "preheader": "Aviso de seguridad de tu cuenta.",
        "body_html": (
            "<h1>Contraseña actualizada</h1>"
            "<p>Hola {{ user_name }}:</p>"
            "<p>La contraseña de tu cuenta de SAVAX se cambió el {{ changed_at }}.</p>"
            "<p>Si fuiste vos, no tenés que hacer nada. Si no reconocés este cambio, "
            "restablecé tu contraseña ahora:</p>" + BUTTON % "Restablecer contraseña"
        ),
        "body_text": (
            "Hola {{ user_name }}:\n\nLa contraseña de tu cuenta de SAVAX se cambió el {{ changed_at }}.\n"
            "Si no reconocés este cambio, restablecela acá: {{ action_url }}"
        ),
    },
    (MessageKey.PASSWORD_CHANGED, E, "", "en"): {
        "subject": "Your SAVAX password was changed",
        "preheader": "Security notice for your account.",
        "body_html": (
            "<h1>Password updated</h1>"
            "<p>Hi {{ user_name }},</p>"
            "<p>The password of your SAVAX account was changed on {{ changed_at }}.</p>"
            "<p>If this was you, there's nothing else to do. If you don't recognise this change, "
            "reset your password now:</p>" + BUTTON % "Reset password"
        ),
        "body_text": (
            "Hi {{ user_name }},\n\nThe password of your SAVAX account was changed on {{ changed_at }}.\n"
            "If you don't recognise this change, reset it here: {{ action_url }}"
        ),
    },
    (MessageKey.WELCOME, E, "", ""): {
        "subject": "Bienvenido a SAVAX, {{ business_name }} ya está en línea",
        "preheader": "Tu página de reservas está lista. Te contamos los siguientes pasos.",
        "body_html": (
            "<h1>¡Bienvenido a SAVAX!</h1>"
            "<p>Hola {{ user_name }}:</p>"
            "<p><strong>{{ business_name }}</strong> ya tiene su página de reservas: "
            '<a href="{{ booking_url }}">{{ booking_url }}</a></p>'
            "<p>Para empezar a recibir reservas:</p>"
            "<ol><li>Configura tus horarios.</li><li>Crea tus servicios y precios.</li>"
            "<li>Comparte tu enlace o añade el botón de reserva a tu web e Instagram.</li></ol>"
            + BUTTON
            % "Ir a mi gestión"
        ),
        "body_text": (
            "Hola {{ user_name }}:\n\n{{ business_name }} ya tiene su página de reservas: {{ booking_url }}\n\n"
            "1. Configura tus horarios.\n2. Crea tus servicios.\n3. Comparte tu enlace.\n\n"
            "Entra en tu gestión: {{ action_url }}"
        ),
    },
    (MessageKey.WELCOME, E, "AR", ""): {
        "subject": "Bienvenido a SAVAX, {{ business_name }} ya está en línea",
        "preheader": "Tu página de turnos está lista. Te contamos los próximos pasos.",
        "body_html": (
            "<h1>¡Bienvenido a SAVAX!</h1>"
            "<p>Hola {{ user_name }}:</p>"
            "<p><strong>{{ business_name }}</strong> ya tiene su página de turnos: "
            '<a href="{{ booking_url }}">{{ booking_url }}</a></p>'
            "<p>Para empezar a recibir turnos:</p>"
            "<ol><li>Configurá tus horarios.</li><li>Creá tus servicios y precios.</li>"
            "<li>Compartí tu enlace o sumá el botón de reserva a tu web e Instagram.</li></ol>"
            + BUTTON
            % "Ir a mi gestión"
        ),
        "body_text": (
            "Hola {{ user_name }}:\n\n{{ business_name }} ya tiene su página de turnos: {{ booking_url }}\n\n"
            "1. Configurá tus horarios.\n2. Creá tus servicios.\n3. Compartí tu enlace.\n\n"
            "Entrá a tu gestión: {{ action_url }}"
        ),
    },
    (MessageKey.WELCOME, E, "", "en"): {
        "subject": "Welcome to SAVAX, {{ business_name }} is live",
        "preheader": "Your booking page is ready. Here are the next steps.",
        "body_html": (
            "<h1>Welcome to SAVAX!</h1>"
            "<p>Hi {{ user_name }},</p>"
            "<p><strong>{{ business_name }}</strong> now has its booking page: "
            '<a href="{{ booking_url }}">{{ booking_url }}</a></p>'
            "<p>To start getting bookings:</p>"
            "<ol><li>Set your opening hours.</li><li>Create your services and prices.</li>"
            "<li>Share your link or add the booking button to your website and Instagram.</li></ol>"
            + BUTTON
            % "Go to my dashboard"
        ),
        "body_text": (
            "Hi {{ user_name }},\n\n{{ business_name }} now has its booking page: {{ booking_url }}\n\n"
            "1. Set your hours.\n2. Create your services.\n3. Share your link.\n\nDashboard: {{ action_url }}"
        ),
    },
    (MessageKey.EMAIL_CHANGED, E, "", ""): {
        "subject": "El email de acceso de tu cuenta SAVAX ha cambiado",
        "preheader": "Aviso de seguridad de tu cuenta.",
        "body_html": (
            "<h1>Email de acceso actualizado</h1>"
            "<p>Hola {{ user_name }}:</p>"
            "<p>El email con el que accedes a SAVAX{% if business_name %} (<strong>{{ business_name }}</strong>)"
            "{% endif %} se cambió a <strong>{{ new_email }}</strong> el {{ changed_at }}.</p>"
            "<p>Si no reconoces este cambio, escríbenos de inmediato a {{ support_email }}.</p>"
        ),
        "body_text": (
            "Hola {{ user_name }}:\n\nEl email de acceso de tu cuenta SAVAX se cambió a {{ new_email }} "
            "el {{ changed_at }}.\nSi no reconoces este cambio, escríbenos a {{ support_email }}."
        ),
    },
    (MessageKey.EMAIL_CHANGED, E, "AR", ""): {
        "subject": "Cambió el email de acceso de tu cuenta SAVAX",
        "preheader": "Aviso de seguridad de tu cuenta.",
        "body_html": (
            "<h1>Email de acceso actualizado</h1>"
            "<p>Hola {{ user_name }}:</p>"
            "<p>El email con el que entrás a SAVAX{% if business_name %} (<strong>{{ business_name }}</strong>)"
            "{% endif %} se cambió a <strong>{{ new_email }}</strong> el {{ changed_at }}.</p>"
            "<p>Si no reconocés este cambio, escribinos ya a {{ support_email }}.</p>"
        ),
        "body_text": (
            "Hola {{ user_name }}:\n\nEl email de acceso de tu cuenta SAVAX se cambió a {{ new_email }} "
            "el {{ changed_at }}.\nSi no reconocés este cambio, escribinos a {{ support_email }}."
        ),
    },
    (MessageKey.EMAIL_CHANGED, E, "", "en"): {
        "subject": "Your SAVAX login email was changed",
        "preheader": "Security notice for your account.",
        "body_html": (
            "<h1>Login email updated</h1>"
            "<p>Hi {{ user_name }},</p>"
            "<p>The email you use to sign in to SAVAX was changed to <strong>{{ new_email }}</strong> "
            "on {{ changed_at }}.</p>"
            "<p>If you don't recognise this change, contact us right away at {{ support_email }}.</p>"
        ),
        "body_text": (
            "Hi {{ user_name }},\n\nYour SAVAX login email was changed to {{ new_email }} on {{ changed_at }}.\n"
            "If you don't recognise this change, contact {{ support_email }}."
        ),
    },
    (MessageKey.PASSWORD_RESET, W, "", ""): {
        "body_text": "SAVAX: restablece tu contraseña aquí (válido {{ valid_hours }} h): {{ action_url }}",
        "whatsapp_template_name": "savax_password_reset",
    },
}

# Variables available per message, shown in the admin.
VARIABLES: dict[str, list[str]] = {
    MessageKey.PASSWORD_RESET: ["user_name", "business_name", "action_url", "valid_hours"],
    MessageKey.PASSWORD_CHANGED: ["user_name", "business_name", "action_url", "changed_at"],
    MessageKey.WELCOME: ["user_name", "business_name", "booking_url", "action_url"],
    MessageKey.EMAIL_CHANGED: ["user_name", "business_name", "new_email", "changed_at"],
}
COMMON_VARIABLES = ["site_url", "support_email", "year"]

SAMPLE_CONTEXT = {
    "user_name": "Laura",
    "business_name": "Centro Demo Bienestar",
    "action_url": "https://savax.app/gestion/",
    "booking_url": "https://savax.app/demo/",
    "valid_hours": 2,
    "changed_at": "1 dic 2026, 10:30",
    "new_email": "laura@nuevo.com",
}
