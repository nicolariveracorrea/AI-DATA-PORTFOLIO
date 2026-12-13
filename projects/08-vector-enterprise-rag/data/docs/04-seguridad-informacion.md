---
title: Política de seguridad de la información
---

# Política de seguridad de la información

**Empresa ficticia:** Nexo Andino S.A. · **Versión:** 2026.1 · **Clasificación:** interna.

Todo colaborador, proveedor y contratista protege la información de la empresa y de sus
clientes. La seguridad es responsabilidad compartida: Tecnología define controles y cada
persona reporta riesgos o incidentes sin temor a represalias.

## Acceso e identidad

El acceso se concede por mínimo privilegio y se revisa trimestralmente. Es obligatorio usar
**MFA** en correo, VPN, repositorios y sistemas de producción. Las cuentas privilegiadas se
revisan cada 90 días y no pueden compartirse. Las contraseñas deben tener al menos **14
caracteres**, no reutilizarse y almacenarse en el gestor corporativo. El cambio de contraseña
es inmediato ante sospecha de compromiso.

El acceso se revoca el último día laborable del colaborador o dentro de las 4 horas
siguientes a un despido. Los accesos temporales de proveedores expiran en 30 días como
máximo y requieren patrocinador interno.

## Clasificación de la información

- **Pública:** comunicados aprobados y material de marketing.
- **Interna:** políticas, procesos y reportes sin datos personales.
- **Confidencial:** datos de clientes, contratos, finanzas y código fuente.
- **Restringida:** credenciales, datos de salud, investigaciones y secretos comerciales.

La información confidencial y restringida debe almacenarse solo en repositorios aprobados,
cifrarse en tránsito y en reposo, y compartirse por enlaces con acceso controlado. Se prohíbe
enviar datos restringidos por correo masivo o mensajería personal.

## Incidentes de seguridad

Un incidente es cualquier evento que comprometa o pueda comprometer confidencialidad,
integridad o disponibilidad. Ejemplos: phishing exitoso, pérdida de equipo, acceso no
autorizado, malware, fuga de datos o configuración insegura. Todo colaborador debe reportar
el incidente al equipo de Seguridad **dentro de 1 hora** desde que lo detecta, escribiendo a
**seguridad@nexo.example** o usando el botón de emergencia del portal.

No se debe intentar ocultar, investigar por cuenta propia ni contactar al atacante. Seguridad
clasifica severidad, contiene el incidente y activa comunicación con Legal y Privacidad. Los
incidentes con datos personales se escalan en un plazo máximo de 72 horas para evaluación
regulatoria.

## Dispositivos y redes

Los equipos deben tener disco cifrado, actualizaciones automáticas, bloqueo de pantalla a
los 5 minutos y antivirus administrado. Se prohíbe conectar memorias USB no autorizadas;
cuando se requiera intercambio, se usa el portal seguro. La instalación de software solo se
realiza desde el catálogo aprobado. El uso de VPN es obligatorio fuera de la red corporativa.

## Desarrollo seguro

El código se revisa antes de integrarse, no se almacenan secretos en repositorios y las
dependencias se escanean automáticamente. Los entornos de producción no usan datos reales
en pruebas salvo autorización de Privacidad y enmascaramiento. Los cambios críticos requieren
aprobación adicional y registro de auditoría.

## Phishing e ingeniería social

Se debe verificar remitente, enlaces y urgencia inusual antes de abrir adjuntos. Los pagos o
cambios de datos bancarios se confirman por un canal alternativo. Si se hizo clic en un enlace
sospechoso, se reporta de inmediato aunque no se hayan ingresado credenciales. Las pruebas de
concientización internas se comunican al equipo de Seguridad y nunca se usan como sanción
automática.

## Consecuencias y excepciones

El incumplimiento puede derivar en medidas disciplinarias y, cuando corresponda, acciones
legales. Las excepciones técnicas se solicitan a Seguridad, tienen dueño, justificación y
fecha de expiración. Las dudas se canalizan a **seguridad@nexo.example**.
