# ruff: noqa: E501
"""Initial SAVAX legal texts (v1.0). Generic drafts: review with counsel before production use."""

TERMS_ES = """<p>Estos términos regulan el uso de la plataforma de reservas SAVAX por parte de las personas que reservan citas con los negocios que utilizan SAVAX (el «Negocio»).</p>
<h2>1. Qué es SAVAX</h2><p>SAVAX es un proveedor tecnológico que permite al Negocio publicar su disponibilidad, recibir reservas y, en su caso, cobrar pagos online. El servicio reservado lo presta exclusivamente el Negocio, que es responsable de su calidad, precio y condiciones.</p>
<h2>2. Reservas</h2><p>La reserva se confirma cuando lo indica la plataforma. Si el servicio requiere pago, la plaza se bloquea durante un tiempo limitado (15 minutos) y se libera si el pago no se completa.</p>
<h2>3. Pagos, cancelaciones y reembolsos</h2><p>Los pagos se procesan mediante proveedores de pago (Stripe o Mercado Pago). La política de cancelación aplicable es la del Negocio y se muestra antes de pagar. Puedes gestionar o cancelar tu cita con el enlace personal que recibes al reservar.</p>
<h2>4. Uso correcto</h2><p>Te comprometes a facilitar datos veraces y a no realizar reservas fraudulentas. Las ausencias reiteradas pueden hacer que el Negocio exija pago por adelantado.</p>
<h2>5. Responsabilidad</h2><p>SAVAX no es parte del contrato de servicio entre tú y el Negocio. Cualquier reclamación sobre el servicio debe dirigirse al Negocio.</p>
<h2>6. Cambios</h2><p>Podemos actualizar estos términos. Cada reserva queda vinculada a la versión aceptada en ese momento.</p>"""

PRIVACY_ES = """<p>Esta política explica cómo se tratan tus datos personales cuando reservas a través de SAVAX, conforme al Reglamento (UE) 2016/679 (RGPD) y la LOPDGDD.</p>
<h2>1. Responsables</h2><p>El Negocio con el que reservas es responsable del tratamiento de los datos de su cita. SAVAX actúa como encargado del tratamiento por cuenta del Negocio.</p>
<h2>2. Datos y finalidad</h2><p>Nombre, teléfono, email, notas de la cita y datos técnicos (IP, navegador) para gestionar la reserva, enviarte confirmaciones y recordatorios, y conservar la prueba de tu aceptación.</p>
<h2>3. Base jurídica</h2><p>La ejecución del contrato de servicio y tu consentimiento.</p>
<h2>4. Conservación</h2><p>Mientras el Negocio mantenga la relación contigo y, después, durante los plazos legales aplicables.</p>
<h2>5. Destinatarios</h2><p>Proveedores necesarios para prestar el servicio (alojamiento, email, pagos). No vendemos tus datos.</p>
<h2>6. Derechos</h2><p>Puedes ejercer tus derechos de acceso, rectificación, supresión, oposición, limitación y portabilidad ante el Negocio o escribiendo a SAVAX, y reclamar ante la Agencia Española de Protección de Datos.</p>"""

PRIVACY_MX = """<p>Aviso de privacidad conforme a la Ley Federal de Protección de Datos Personales en Posesión de los Particulares (LFPDPPP).</p>
<h2>1. Responsable</h2><p>El negocio con el que agendas tu cita es responsable de tus datos personales. SAVAX actúa como encargado y los trata por su cuenta.</p>
<h2>2. Datos y finalidades</h2><p>Nombre, teléfono, correo electrónico, notas de la cita y datos técnicos (IP, navegador). Finalidades primarias: agendar y gestionar tu cita, enviarte confirmaciones y recordatorios, y conservar la evidencia de tu aceptación.</p>
<h2>3. Transferencias</h2><p>Solo a proveedores necesarios para el servicio (alojamiento, correo, pagos).</p>
<h2>4. Derechos ARCO</h2><p>Puedes ejercer tus derechos de Acceso, Rectificación, Cancelación y Oposición, o revocar tu consentimiento, contactando al negocio o a SAVAX.</p>
<h2>5. Cambios</h2><p>Cualquier cambio a este aviso se publicará en esta página con una nueva versión.</p>"""

PRIVACY_AR = """<p>Política de privacidad conforme a la Ley 25.326 de Protección de los Datos Personales.</p>
<h2>1. Responsable</h2><p>El negocio con el que sacás el turno es responsable de la base de datos. SAVAX presta el servicio tecnológico por cuenta del negocio.</p>
<h2>2. Datos y finalidad</h2><p>Nombre, teléfono, email, notas del turno y datos técnicos (IP, navegador) para gestionar el turno, enviarte confirmaciones y recordatorios y conservar la constancia de tu aceptación.</p>
<h2>3. Derechos</h2><p>Podés ejercer los derechos de acceso, rectificación y supresión en forma gratuita (art. 14, inc. 3 de la Ley 25.326). La Agencia de Acceso a la Información Pública, órgano de control de la Ley 25.326, atiende denuncias y reclamos.</p>
<h2>4. Cesiones</h2><p>Solo a proveedores necesarios para el servicio (hosting, email, pagos).</p>"""

TERMS_EN = """<p>These terms govern the use of the SAVAX booking platform by people who book appointments with businesses that use SAVAX (the "Business").</p>
<h2>1. What SAVAX is</h2><p>SAVAX is a technology provider. The booked service is provided solely by the Business, which is responsible for its quality, price and conditions.</p>
<h2>2. Bookings and payments</h2><p>Paid bookings hold the slot for a limited time (15 minutes). Payments are processed by payment providers (Stripe or Mercado Pago). The Business's cancellation policy is shown before paying.</p>
<h2>3. Changes</h2><p>We may update these terms. Each booking is linked to the version accepted at that time.</p>"""

PRIVACY_EN = """<p>This policy explains how your personal data is processed when you book through SAVAX.</p>
<h2>1. Controller</h2><p>The Business you book with is the controller of your booking data; SAVAX processes it on the Business's behalf.</p>
<h2>2. Data and purpose</h2><p>Name, phone, email, appointment notes and technical data (IP, browser) to manage your booking, send confirmations and reminders, and keep evidence of your acceptance.</p>
<h2>3. Your rights</h2><p>You can request access, correction or deletion of your data by contacting the Business or SAVAX.</p>"""

DOCUMENTS = [
    ("TERMS", "", "", "Términos y condiciones de uso", TERMS_ES),
    ("TERMS", "", "en", "Terms and conditions", TERMS_EN),
    ("PRIVACY", "", "", "Política de privacidad", PRIVACY_ES),
    ("PRIVACY", "MX", "", "Aviso de privacidad", PRIVACY_MX),
    ("PRIVACY", "AR", "", "Política de privacidad", PRIVACY_AR),
    ("PRIVACY", "", "en", "Privacy policy", PRIVACY_EN),
]
