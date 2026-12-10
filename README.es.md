# Heartbeat Monitor: Agente de Monitorización de Alto Rendimiento

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.14-blue.svg" alt="Python 3.14">
  <img src="https://img.shields.io/badge/FastAPI-0.109-009688.svg" alt="FastAPI">
  <img src="https://img.shields.io/badge/AlpineJS-3.x-8bc34a.svg" alt="AlpineJS">
  <img src="https://img.shields.io/badge/Docker-passing-brightgreen.svg" alt="Docker Build Status">
</p>

<p align="center">
  <img src="assets/heartbeat-dashboard.png" alt="Heartbeat Monitor Dashboard" width="60%">
</p>

Un sistema de observabilidad ligero, modular y concurrente diseñado específicamente para entornos Dockerizados. Este sistema no solo verifica la disponibilidad, sino que optimiza la latencia de red, gestiona el estado de los servicios con una arquitectura resiliente y ofrece visualización en tiempo real.

Desarrollado en **Python 3.14 (Alpine)**, enfocado en la eficiencia de recursos y la precisión de métricas.

## 📊 Dashboard de Analítica

El sistema incluye un panel de control moderno para visualizar la salud de tu infraestructura.

* **Frontend:** Construido con **AlpineJS** y **Apache ECharts**. Ligero, sin build-step complejo, con actualizaciones en tiempo real ("Live Mode") y visualización de **Jitter**.
* **Visualización Semántica:** La salud de los servicios se representa mediante una paleta de colores enriquecida:
  * 🟢 **Healthy (Saludable):** El servicio responde correctamente (2xx/3xx).
  * 🔴 **Down (Caído):** Conexión rechazada o contenedor detenido.
  * 🟠 **Error:** El servidor retornó un error (HTTP 5xx).
  * 🟡 **Timeout:** La petición excedió el tiempo de espera configurado.
  * ⚪ **Unknown (Desconocido):** Error interno de monitorización o fallo inesperado.
* **Backend:** API RESTful de alto rendimiento con **FastAPI**.
  * **SSR:** Renderizado del lado del servidor (Jinja2) para inyección segura de configuración (ej. scripts de analítica).
  * **Resolución Dinámica:** (`TARGET_DATA_POINTS = 30`) para garantizar gráficos fluidos sin importar el rango de tiempo consultado (desde 5 minutos hasta 30 días).

## 🏗️ Arquitectura del Sistema

El sistema utiliza un patrón de **Productor-Consumidor desacoplado** a través de la base de datos compartida.

```ascii
+----------------------+           +---------------------------+
|   HEARTBEAT AGENT    |  (Write)  |        SQLITE (WAL)       |
| (Python / Productor) |---------->|   (Persistencia Híbrida)  |
+----------------------+           +---------------------------+
          ^                                    ^
          | (10s Loop)                         |
          |                                    | (Read-Only :ro)
+---------+------------+           +-----------+---------------+
| Servicios / Docker   |           |     DASHBOARD BACKEND     |
| (Target a Monitorear)|           |   (FastAPI / Consumidor)  |
+----------------------+           +-----------+---------------+
                                               ^
                                               | (JSON / REST)
                                               v
                                   +---------------------------+
                                   |     DASHBOARD FRONTEND    |
                                   |(AlpineJS / Apache ECharts)|
                                   +---------------------------+
```

1. **Agente (Escritura):** Tiene acceso exclusivo de escritura a la DB. Usa modo WAL para no bloquear lecturas.
2. **Dashboard (Lectura):** Monta el volumen de datos como `read-only` (`:ro`). Si el agente cae, el dashboard sigue mostrando datos históricos.
3. **Frontend:** Consume la API del backend mediante *polling* inteligente sincronizado con el ciclo del agente (cada 10s).

## 🚀 Características Técnicas Destacadas

Más que un simple script de "ping", este proyecto implementa patrones de ingeniería para resolver problemas comunes en monitorización distribuida:

* **⚡ Arquitectura Concurrente:** Implementación de `ThreadPoolExecutor` para paralelizar operaciones de I/O (solicitudes HTTP, consultas a sockets Docker), desacoplando la recolección de métricas del bloqueo de red y garantizando ciclos de ejecución precisos.
* **🧠 Red Inteligente (Smart Networking):**
  * **DNS Override & Host Injection:** Mecanismo capaz de interceptar tráfico hacia servicios internos, resolviendo directamente a IPs locales e inyectando cabeceras `Host`. Esto elimina la latencia de resolución DNS externa y el overhead de SSL en redes internas (reducción de ~50ms a ~2ms).
  * **IPv4 Enforcement:** Adaptadores HTTP personalizados a nivel de transporte para mitigar los retrasos de resolución IPv6 comunes en contenedores Alpine Linux.
* **🐳 Protocolo Docker Nativo & Resiliente:**
  * Soporte para el esquema `docker:<container_name>`, permitiendo verificaciones de salud directas contra el socket Unix de Docker.
  * **Auto-Reconexión:** Sistema de *lazy-loading* que maneja caídas o reinicios del servicio Docker sin crashear el agente, reportando claramente "Docker Socket Unavailable" hasta que el servicio se recupera.
* **🛡️ Persistencia de Alto Rendimiento:**
  * Uso de SQLite en modo **WAL (Write-Ahead Logging)** para permitir alta concurrencia en operaciones de lectura/escritura sin bloqueos de base de datos.
  * **Indexación Avanzada:** Implementación de índices compuestos ("Covering Indexes") y calibración automática del optimizador (`ANALYZE`) al inicio, garantizando consultas analíticas en milisegundos incluso con millones de registros históricos.
* **🔒 Seguridad por Diseño (Security by Design):** La API del dashboard implementa sanitización estricta en el borde (*Edge Sanitization*). Oculta automáticamente detalles de infraestructura (URLs internas, puertos) y enmascara excepciones técnicas de Python para evitar fugas de información, permitiendo que el dashboard sea público de forma segura.
* **🔔 Gestión de Estado con "Debounce":** Sistema de alertas inteligente que filtra falsos positivos mediante umbrales de cambio de estado configurables y lógica de reintentos automática ante fallos del webhook.

## ⚙️ Flujo de Ejecución del Agente

El agente opera en un bucle principal, ejecutándose cada 10 segundos, coordinando la recolección, procesamiento y notificación.

```ascii
[ INICIO ]
    |
    v
[ 1. Cargar Configuración (.env) ]
    |
    v
[ 2. Init Base de Datos (SQLite WAL) ]
    |
    +---> [ BUCLE PRINCIPAL (Cada 10s) ] <--------------------------+
            |                                                       |
            |-- (A) Métricas Sistema (CPU/RAM) [Síncrono]           |
            |                                                       |
            |-- (B) Health Checks [ThreadPoolExecutor / Paralelo]   |
            |       |--> HTTP/HTTPS (Smart Request)                 |
            |       |--> Docker Socket                              |
            |       +--> Ping Internet                              |
            |                                                       |
            v                                                       |
    [ 3. Procesar Estado (Debounce Logic) ]                         |
            |                                                       |
            +--- ¿Cambio de Estado? ---> [ Enviar Alerta (Telegram) ] |
            |                                                       |
            +--- ¿Internet OK? --------> [ Enviar Heartbeat (CF) ]  |
            |                                                       |
            v                                                       |
    [ 4. Persistencia (Guardar Métricas en DB) ] -------------------+
```

### Flujo de Ejecución Detallado (Ciclo de 10s)

1. **Inicialización:** Carga de configuración y establecimiento de conexiones persistentes (Keep-Alive).
2. **Métricas de Sistema (Síncrono):** Lectura instantánea de CPU/RAM/Disco (`psutil`).
3. **Health Checks (Paralelo)::** Se lanzan hilos concurrentes para verificar todos los servicios configurados y la conectividad a Internet.
4. **Procesamiento de Estado:** Se evalúan los cambios (Healthy <-> Error/Down/Timeout) contra los umbrales definidos.
5. **Notificación/Heartbeat:** Si hay cambios críticos o corresponde un latido, se envían payloads JSON optimizados a los endpoints externos.
6. **Persistencia:** Se realiza un commit atómico de todas las métricas del ciclo en la base de datos local.
7. **Mantenimiento Diario (background):** Una vez al día, un hilo daemon genera el resumen del día cerrado y purga el crudo más allá de `RAW_RETENTION_DAYS`; el loop de monitoreo sigue funcionando sin afectación.

## 📂 Estructura del Código (Monorepo)

El proyecto ha evolucionado hacia una arquitectura de **Monorepo** para gestionar tanto el agente principal como las herramientas de visualización y desarrollo:

```text
/
├── apps/
│   ├── heartbeat/           # Agente de Monitorización (Python Service)
│   │   ├── main.py          # Orquestador principal.
│   │   ├── config.py        # Gestión de configuración.
│   │   ├── monitors.py      # Lógica de health checks y métricas.
│   │   ├── alerts.py        # Gestión de estado y notificaciones.
│   │   ├── network.py       # Capa de red (Smart Request, IPv4).
│   │   ├── rollup.py        # Job diario de rollups + retención de crudo.
│   │   └── database.py      # Persistencia SQLite.
│   ├── dashboard/           # Panel de Visualización (Nuevo)
│   │   ├── backend/         # API FastAPI para analítica.
│   │   └── frontend/        # UI Reactiva (AlpineJS + Apache ECharts).
│   └── mocks/               # Mock Server para desarrollo local
│       ├── server.py        # Servidor Python de pruebas.
│       └── templates/       # UI del Mock Controller.
├── data/                    # Volúmenes persistentes (DBs, logs)
│   ├── metrics.db           # Base de datos Producción.
│   ├── metrics_dev.db       # Base de datos Desarrollo.
│   └── ...
├── docker-compose.prod.yml  # Stack Producción (Agente + Dashboard).
├── docker-compose.dev.yml   # Stack Desarrollo (Agente + Dashboard + Mock).
├── .env.prod.example        # Plantilla env Producción.
├── .env.dev.example         # Plantilla env Desarrollo.
└── ...
```

### Descripción de Módulos (Heartbeat Agent)

* **`main.py`**: Contiene el bucle principal de ejecución de la aplicación. Coordina la inicialización, la recolección de datos, el procesamiento de estado y la persistencia de métricas.
* **`config.py`**: Centraliza la lectura de variables de entorno, la definición de constantes globales y el parseo de la configuración de servicios a monitorizar.
* **`monitors.py`**: Agrupa las funciones responsables de obtener datos del sistema (CPU, RAM, Disco) y realizar los health checks HTTP/HTTPS y Docker.
* **`alerts.py`**: Implementa la lógica de gestión de estado transitorio y estable, así como el envío directo de notificaciones a Telegram (Bot API) y la comunicación de latidos al worker de Cloudflare.
* **`network.py`**: Provee la capa de abstracción para red, incluyendo optimización de sesiones y la lógica `smart_request` para DNS Override.
* **`database.py`**: Encapsula todas las operaciones relacionadas con la base de datos SQLite y el guardado de métricas recolectadas en cada ciclo.
* **`rollup.py`**: Genera los resúmenes diarios pre-agregados (globales + por servicio, con deciles/percentiles) y purga el crudo fuera de la ventana de retención. También ejecutable suelto para backfills.

## Monitorización de Servicios

La funcionalidad principal del agente es monitorizar el estado de múltiples servicios web, reportarlo al worker y generar alertas si su estado cambia de forma persistente.

### Configuración Dinámica

Los servicios se configuran dinámicamente mediante variables de entorno. El agente descubre automáticamente cualquier variable que comience con `SERVICE_URL_`.

1. **`SERVICE_URL_{nombre}`**: La URL a chequear. El sufijo `{nombre}` actúa como identificador del servicio.
   * Ejemplo: `SERVICE_URL_nextjs=https://www.ejemplo.com` -> Monitoriza el servicio "nextjs".

Un servicio se considera `"healthy"` si responde con un código `2xx` o `3xx`. Otros códigos resultan en estados específicos como `"error"` (para códigos 5xx).

### Estados de Servicio (Taxonomía Enriquecida)

El sistema utiliza un modelo de estados granular para proporcionar diagnósticos precisos:

* `healthy`: El servicio respondió con 2xx/3xx.
* `down`: Conexión rechazada o contenedor detenido.
* `error`: Error de servidor HTTP 5xx.
* `timeout`: Sin respuesta dentro de `SERVICE_TIMEOUT_SECONDS`.
* `unknown`: La lógica de monitoreo falló al ejecutarse.

### Configuración Avanzada de Servicios

El monitor soporta características avanzadas para cubrir casos de uso complejos, como servicios internos o endpoints protegidos.

#### 1. Monitoreo Directo de Contenedores (`docker:`)

Para servicios de infraestructura (como Nginx, túneles, bases de datos) que no exponen un puerto HTTP accesible fácilmente, puedes usar el protocolo `docker:`. Esto verifica directamente si el contenedor está en estado `running`.

* **Sintaxis:** `SERVICE_URL_<nombre>="docker:<nombre_del_contenedor>"`
* **Ejemplo:** `SERVICE_URL_nginx="docker:mi-contenedor-nginx"`
* **Nota:** Requiere que el agente tenga acceso al socket de Docker (`/var/run/docker.sock`).

#### 2. Headers HTTP Personalizados

Algunos endpoints de salud requieren autenticación o headers específicos para responder correctamente. Puedes definirlos usando variables de entorno con el prefijo `SERVICE_HEADERS_`.

* **Sintaxis:** `SERVICE_HEADERS_<nombre>="Header1:Value1,Header2:Value2"`
* **Ejemplo:**

    ```bash
    SERVICE_URL_api="https://mi-api.com/health"
    SERVICE_HEADERS_api="x-health-check:true,Authorization:Bearer mi-token"
    ```

### Optimización de Latencia (DNS Override)

Para entornos donde los servicios residen en la misma red local o servidor (ej: contenedores Docker detrás de un Nginx en el host), el agente permite configurar una IP de anulación de DNS (`INTERNAL_DNS_OVERRIDE_IP`) para reducir drásticamente la latencia.

* **Funcionamiento:** Si se define esta variable, el agente interceptará las peticiones a los servicios monitorizados, resolverá el dominio directamente a la IP especificada, forzará el uso de HTTP (evitando el handshake SSL innecesario en la red interna) e inyectará el encabezado `Host` correcto.
* **Beneficio:** Reduce la latencia de ~50ms a ~1-3ms al saltarse la resolución DNS externa y el enrutamiento público.
* **Configuración:** Ver variable `INTERNAL_DNS_OVERRIDE_IP` en `.env`.

### Payload de Estado de Salud

En cada ciclo, el agente construye un payload JSON que resume el estado de salud de los servicios y lo envía al `HEARTBEAT_URL`. El payload ahora incluye los estados enriquecidos para procesamiento avanzado en el worker.

* **Estructura del Payload:**

    ```json
    {
      "services": {
        "nextjs": { "status": "healthy" },
        "strapi": { "status": "down" },
        "umami": { "status": "timeout" }
      }
    }
    ```

## Gestión de Estado y Alertas

Para evitar falsas alarmas por fallos transitorios y gestionar las notificaciones de forma centralizada, el agente implementa una **arquitectura de estado unificada**.

Toda la lógica de estado se gestiona a través de una única función genérica, `check_state_change`, y se almacena en un diccionario global en memoria, `global_states`. Este enfoque permite monitorear cualquier item (el worker principal o servicios individuales) usando las mismas reglas, evitando la duplicación de código.

### Lógica de Notificación

El sistema envía alertas directo a Telegram (`TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`) bajo las siguientes condiciones, incluyendo ahora mecanismos de robustez y detalle:

1. **Robustez y Reintentos:**
    * Si el envío de la alerta falla (por ejemplo, timeout del webhook), el sistema reintenta automáticamente hasta **3 veces** antes de desistir, asegurando que las alertas críticas lleguen a su destino.

2. **Alertas Enriquecidas:**
    * **Servicio Caído:** Incluye la razón específica del fallo (ej: `HTTP 500`, `Timeout`, `Container Exited`) para facilitar el diagnóstico inmediato.
    * **Servicio Recuperado:** Muestra la latencia actual del servicio tras la recuperación.
    * **Timestamp:** Todas las alertas incluyen la fecha y hora exacta del evento (zona horaria configurada) para una auditoría precisa.

3. **Condiciones de Disparo:**
    * **Caída de Servicio:** Tras `STATUS_CHANGE_THRESHOLD` fallos consecutivos (down/error/timeout).
    * **Recuperación de Servicio:** Inmediata al primer éxito.
    * **Estado del Worker:** Monitorización de cambios de estado del propio worker de Cloudflare con alertas contextuales.

Este mecanismo asegura que solo se notifiquen los cambios de estado confirmados, aplicando una lógica consistente a todos los elementos monitoreados.

## 💾 Persistencia de Datos (Esquema Relacional)

El sistema utiliza **SQLite** en modo **WAL (Write-Ahead Logging)** para permitir escrituras de alta concurrencia desde el agente y lecturas simultáneas desde el dashboard sin bloqueos. El esquema ha sido normalizado para soportar consultas analíticas eficientes.

### Tabla 1: `monitoring_cycles` (Hechos Globales)

Almacena una fila por cada ciclo de ejecución (10s).

| Columna | Tipo | Descripción |
| :--- | :--- | :--- |
| `id` | `TEXT (PK)` | UUID único del ciclo. |
| `timestamp_lima`| `TEXT` | Marca de tiempo ISO8601 (Indexado). |
| `cpu_percent` | `REAL` | Uso de CPU global. |
| `ram_percent` | `REAL` | Uso de RAM global. |
| `disk_percent`| `REAL` | Uso de disco raíz. |
| `uptime_seconds`| `REAL` | Uptime del sistema host. |
| `container_count`| `INTEGER`| Total de contenedores Docker corriendo. |
| `internet_status` | `BOOLEAN`| `1` (Online) / `0` (Offline). |
| `ping_ms` | `REAL` | Latencia a Internet (ICMP/HTTP Ping). |
| `worker_status` | `INTEGER` | Código de estado HTTP retornado por la API del Cloudflare Worker. <br> - `200`: **Éxito**. Latido recibido y procesado. <br> - `220`: **Advertencia (Ciego)**. Recibido pero estado anterior desconocido. <br> - `221`: **Advertencia (Fallo en Recuperación)**. Recuperación detectada pero fallo al notificar. <br> - `500`: **Error Crítico del Worker**. Fallo interno en el worker. <br> - `NULL`: **Error del Agente Local**. El script no pudo contactar la API (timeout, red, DNS). |
| `cycle_duration_ms` | `INTEGER` | Tiempo total de ejecución del ciclo. |

### Tabla 2: `service_checks` (Detalle por Servicio)

Almacena el estado individual de cada servicio monitoreado en un ciclo. Relación 1:N con `monitoring_cycles`.

| Columna | Tipo | Descripción |
| :--- | :--- | :--- |
| `id` | `INTEGER (PK)` | Auto-incremental. |
| `cycle_id` | `TEXT (FK)` | Referencia a `monitoring_cycles.id`. |
| `service_name` | `TEXT` | Nombre del servicio (Indexado). |
| `service_url` | `TEXT` | Endpoint verificado. |
| `status` | `TEXT` | Estado semántico: `healthy`, `down`, `error`, `timeout`, `unknown`. |
| `latency_ms` | `REAL` | Tiempo de respuesta del servicio (NULL si está caído). |
| `status_code` | `INTEGER` | Código HTTP de respuesta (ej. 200, 500). |
| `error_message` | `TEXT` | Detalle del error (Timeout, Connection Refused). |

### Tablas 3 y 4: Rollups Diarios (Histórico Pre-agregado)

Para evitar escanear millones de filas al consultar rangos largos, el agente genera un **resumen diario** por cada día cerrado:

* `daily_global_rollups`: una fila por día con ciclos, uptimes (red/worker), distribución de estados del worker y estadísticas de CPU/RAM/Disco/Ping/Ciclo (avg, min, max, jitter) + percentiles en JSON (`d1`–`d9`, `p50`, `p90`, `p95`–`p99`).
* `daily_service_rollups`: una fila por (día, servicio) con conteos por estado (healthy/down/error/timeout/unknown), uptime %, latencia (avg/min/max/jitter) y percentiles en JSON.

Este resumen es **permanente** (se conserva para auditoría) y es la fuente de los rangos `7d` y `30d` del dashboard, reduciendo la consulta de ~6.5s a milisegundos.

### Retención de Datos Crudos

Un job diario en segundo plano (hilo daemon, no bloquea el loop de 10s) hace, una vez al día:

1. **Rollup:** agrega cualquier día cerrado que aún no tenga resumen (idempotente, recupera cortes).
2. **Purga:** elimina el crudo (`monitoring_cycles`/`service_checks`) anterior a `RAW_RETENTION_DAYS` (30 por defecto). Los rollups nunca se purgan.

El script también puede ejecutarse manualmente:

```bash
docker exec heartbeat-agent-prod python rollup.py --rollup --db /app/data/metrics.db
docker exec heartbeat-agent-prod python rollup.py --purge 30 --db /app/data/metrics.db
```

## 🔌 API del Dashboard (Backend)

El backend del dashboard expone una API REST optimizada para consumo de métricas históricas y en tiempo real. **Nota:** La API implementa sanitización automática para ocultar infraestructura interna (URLs reales) y enmascarar errores técnicos, garantizando una exposición pública segura.

### `GET /api/live`

Retorna el estado actual del sistema y las series de tiempo históricas.

* **Parámetros:**
  * `range` (Query, opcional): Ventana de tiempo. Opciones: `live` (5m), `1h`, `3h`, `6h`, `12h`, `24h`, `7d`, `30d`.

* **Optimización (Resolución Dinámica):**
  El backend aplica automáticamente un algoritmo de *downsampling* basado en la constante `TARGET_DATA_POINTS = 30`.
  * Si pides `24h`, la API agrupará los datos en buckets de ~48 minutos.
  * Si pides `live` (5m), los buckets serán de 10 segundos (raw data).
  * **Beneficio:** El frontend siempre recibe ~30 puntos, manteniendo la renderización rápida y ligera.

* **Rangos largos (`7d` y `30d`):**
  Se sirven desde las tablas de rollups diarios (1 punto por día) más el parcial del día en curso leído del crudo. No escanean el histórico completo, por lo que responden en milisegundos incluso con retención de crudo de 30 días.

* **Métricas Incluidas:**
  * **Jitter:** Calculado como `MAX(latency) - MIN(latency)` por bucket.
  * **Uptime %:** Calculado sobre el total de ciclos en el rango.
  * **Distribución de Estado:** Conteo agrupado por estados semánticos (healthy, down, error, etc).

## ⚙️ Configuración y Variables de Env

El comportamiento del sistema se controla centralizadamente a través de variables de entorno (archivos `.env`).

### Credenciales y Endpoints

| Variable | Requerida | Descripción | Ejemplo |
| :--- | :---: | :--- | :--- |
| `SECRET_KEY` | **Sí** | Clave compartida para autenticar con el Worker de Cloudflare. | `sk_12345abcdef` |
| `HEARTBEAT_URL` | **Sí** | URL del endpoint del Cloudflare Worker para recibir latidos. | `https://worker.dev/api/heartbeat` |
| `TELEGRAM_BOT_TOKEN` | Sí | Token del bot de Telegram para alertas directas. | `123456:ABC...` |
| `TELEGRAM_CHAT_ID` | Sí | ID del chat de Telegram para alertas directas. | `6250609810` |
| `SQLITE_DB_PATH` | No | Ruta interna para el archivo de base de datos. | `data/metrics.db` |

### Monitorización de Servicios

| Variable                | Descripción                                                            | Ejemplo                     |
| :---------------------- | :--------------------------------------------------------------------- | :-------------------------- |
| `SERVICE_URL_{NAME}`    | URL de destino para el health check. Soporta `http(s)://` y `docker:`. | `docker:postgres-container` |
| `SERVICE_HEADERS_{NAME}`| Headers HTTP opcionales (Auth, User-Agent, etc.).                      | `Authorization:Bearer xyz`  |

### Red Avanzada

| Variable | Descripción | Ejemplo |
| :--- | :--- | :--- |
| `INTERNAL_DNS_OVERRIDE_IP` | IP para forzar resolución DNS local. Útil para saltar NAT/Loopback. | `172.17.0.1` |

### Configuración Operacional (Avanzado)

| Variable | Descripción | Defecto |
| :--- | :--- | :--- |
| `LOOP_INTERVAL_SECONDS` | Intervalo del bucle principal del agente (en segundos). | `10` |
| `STATUS_CHANGE_THRESHOLD` | Umbral de confirmación para cambios de estado (Debounce). | `4` |
| `SERVICE_TIMEOUT_SECONDS` | Tiempo de espera máximo para cada health check. | `2` |
| `RAW_RETENTION_DAYS` | Días de datos crudos a conservar; lo anterior se purga tras el rollup (los resúmenes se conservan siempre). | `30` |
| `TARGET_DATA_POINTS` | Densidad de puntos en las gráficas del dashboard (Bucketing). | `30` |
| `TZ` | Zona horaria del sistema (ej. `America/Lima`). | `UTC` |
| `UMAMI_SCRIPT_URL` | URL del script de analítica (opcional). | `https://umami.io/script.js` |
| `UMAMI_WEBSITE_ID` | ID del sitio para analítica (opcional). | `uuid-v4` |

## 🛠️ Configuración y Despliegue

### Entorno de Producción

1. **Clonar el repositorio:**

    ```bash
    git clone https://github.com/iamseb4s/heartbeat-monitor.git
    cd heartbeat-monitor
    ```

2. **Configurar Variables:**
    * Copia `.env.prod.example` a `.env.prod`.
    * Rellena `SECRET_KEY`, `HEARTBEAT_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, y las `SERVICE_URL_*` correspondientes.
3. **Ejecutar:**

    ```bash
    docker compose -f docker-compose.prod.yml up -d --build
    ```

4. **Acceso:**
    * **Dashboard:** `http://localhost:8100` (o la IP/dominio configurado).
    * **Logs del Agente:** `docker logs -f heartbeat-agent-prod`

### Entorno de Desarrollo (Local + Mock)

1. **Configurar Variables:** Copia `.env.dev.example` a `.env.dev`.
2. **Run:** `docker compose -f docker-compose.dev.yml up --build`
3. **Herramientas Disponibles:**
    * **Dashboard:** **<http://localhost:8098>** - Visualización de métricas en tiempo real.
    * **Mock Controller:** **<http://localhost:8099>** - Simular caídas, ver logs y forzar respuestas.

## 🧪 Pruebas (Testing)

El proyecto incluye una suite completa de pruebas unitarias y de integración.

* **Ejecución Manual:** Ejecuta los tests dentro del contenedor de desarrollo:

  ```bash
  docker exec heartbeat-agent-dev pytest
  ```

* **Automatización (Git Hook):** Para ejecutar tests automáticamente antes de cada merge, activa el hook incluido:

  ```bash
  git config core.hooksPath .githooks
  ```
