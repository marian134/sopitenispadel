# Guía: armar un torneo de pádel para un club

Paso a paso para cuando un club nos pide un torneo. Todo se hace desde el panel del
organizador (`/torneos/panel`). Probado de punta a punta, del alta al podio, el 03/12/2026.

## 1. Antes de publicar (con el club)

Pedirle al club:

- Nombre del torneo, fechas (desde y hasta) y precio de la inscripción por pareja.
- Categorías y cupo de cada una (ej. Caballeros 6ta sin cupo, Damas 7ma 8 parejas).
- Cuántas canchas usa, cómo se llaman (Central, Techada…), a qué hora abre y cierra.
- Alias o CBU para que las parejas transfieran.

En el panel:

1. **+ Nuevo torneo**: datos, precio y categorías. El formato ya viene puesto:
   zonas de 3, pasan 2 al cuadro, 2 sets con súper tie-break a 10.
2. **Opciones del cuadro** (opcional): tamaño de zona, cuántos pasan, puntos,
   Copa de Plata, días de cada ronda.
3. **Publicar**. Se abre la inscripción y queda el link para compartir
   (botón de WhatsApp en el panel).

Cuenta gratis: hasta 16 parejas por torneo. Con más, la cuenta tiene que estar en el plan pago
(se cobra por jugador inscripto con el pago confirmado).

## 2. Mientras dura la inscripción

- Cada pareja se anota sola con los datos de los dos y el comprobante de la transferencia.
- En el panel aparece **"Tenés N pagos para revisar"**: ver el comprobante y tocar
  **Confirmar** o **Rechazar**. A los rechazados les llega un mail para subirlo de nuevo.
- Si una pareja no puede jugar en algún horario, lo escribe al anotarse y se ve en el panel
  y en la grilla.
- El sistema no deja anotar el mismo DNI dos veces en una categoría ni pasar el cupo.

## 3. Cerrar y armar las zonas

1. Marcar **cabezas de serie** (1, 2, 3…) en la lista de inscriptos, si el club quiere.
2. **Cerrar inscripción y empezar**.
3. **Armar las zonas** en cada categoría. Solo entran las parejas con el pago confirmado
   (las rechazadas o dadas de baja quedan afuera).
   - Las zonas son de 3. Si no da justo, quedan algunas de 4 (nunca de 2), así todas juegan
     por lo menos 2 partidos. Ej.: 10 parejas → 4+3+3; 11 → 4+4+3; 4 → una zona de 4.
   - Se pueden volver a sortear mientras no haya resultados.

## 4. Horarios: grilla de canchas

Botón **Acomodar en la grilla de canchas**.

1. Abrir **Canchas y turnos**: cantidad y nombre de canchas, duración del turno (90 min),
   primer turno, cierre y descanso mínimo entre partidos de una pareja (30 min).
2. **Ordenar automáticamente** en cada día. No superpone parejas, respeta el descanso y no
   pone una ronda antes que la anterior.
   - Ojo: en una zona de 3 cada pareja juega 2 partidos y necesita descanso. Si el día tiene
     pocos turnos (ej. 18 a 24 hs = 4 turnos), entran 2 partidos por zona y el resto pasa al día
     siguiente. Con turnos desde la mañana entra toda la fase de zonas en un día.
3. Ajustar a mano: tocar un partido y después un turno libre (en la compu también se arrastra).
   Si algo choca, la tarjeta se pone naranja con el motivo.
4. Cuando esté listo: **Mandar por WhatsApp** (link de horarios para las parejas) y, si se quiere,
   **Avisar por mail los horarios de este día**. Mover partidos no manda mails solo.

Las parejas ven sus horarios en `/torneos/<torneo>/horarios`, con buscador por apellido.

## 5. El día del torneo: resultados

En el panel, **Partidos por jugar**. El que sigue está marcado en naranja.

- **Resultado**: escribirlo con los games de la primera pareja, ej. `6-4 6-3` o
  `6-4 3-6 10-8` (el súper tie-break también va como `10/8`).
- **W.O.**: "¿No se jugó o alguien se retiró?" → elegir quién no se presentó.
- **Abandono**: igual, con el score hasta el retiro (ej. `6-2 1-0`).
- **Las parejas también pueden cargarlo** desde su enlace personal (cualquiera de los dos
  jugadores). Cuando la rival lo confirma queda cargado. Si cargan distinto, queda
  **en disputa** y lo define el organizador cargando el resultado.
- La tabla de cada zona se actualiza sola (3 por ganar, +1 por set ganado al que pierde).

## 6. Cuadro, final y podio

1. Con las zonas terminadas: **Pasar los clasificados al cuadro** en cada categoría. Los
   primeros de zona van como cabezas de serie y nadie se cruza en primera ronda con alguien de
   su zona. Si faltan parejas para completar el cuadro, hay pases libres.
2. Poner horarios del cuadro en la grilla (aparecen en "Sin horario" a medida que se definen).
3. Cargar resultados: el ganador pasa solo a la ronda siguiente.
4. Con la final jugada, el podio aparece arriba de todo en la página del torneo y en el panel hay
   un botón para compartirlo por WhatsApp.

## Cómo probarlo antes de mostrarlo

Pruebas automáticas (sobre una copia de la base, no tocan nada real):

- Torneo completo, del alta al podio, con pagos rechazados, bajas, cupo lleno, DNI repetido,
  W.O., abandono y disputa.
- Grilla de canchas: ordenar, mover, sacar, choques y página de horarios.

Para mostrarlo en vivo, levantar el servidor local con una base de prueba y
`TORNEOS_PUBLICO=1`, y crear el torneo desde cero con una cuenta de prueba.
