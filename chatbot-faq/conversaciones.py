"""
Registro de conversaciones · SuperMayorista FAQ
==========================================

SQLite (un archivo, sin servidor) alcanza para el volumen de preguntas
frecuentes de una PyME. Guarda:
  - cada mensaje entrante, saliente y los que el equipo manda a mano (eco)
  - qué clientes quedaron pendientes de respuesta humana
  - hasta cuándo el bot está en pausa con cada cliente
  - los IDs ya procesados (Meta reintenta webhooks: evita contestar dos veces)

Para pasar a PostgreSQL más adelante se reemplaza esta clase con los mismos
métodos.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Dict, List, Optional

ESQUEMA = """
CREATE TABLE IF NOT EXISTS mensajes (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  canal     TEXT NOT NULL,           -- whatsapp | telegram | api
  cliente   TEXT NOT NULL,           -- teléfono o chat_id
  direccion TEXT NOT NULL,           -- entrante | saliente | equipo
  texto     TEXT,
  tipo      TEXT,                    -- faq | bienvenida | automatica | humano | ...
  temas     TEXT,                    -- JSON
  ts        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_msg_cliente ON mensajes(canal, cliente, ts);

CREATE TABLE IF NOT EXISTS contactos (
  canal          TEXT NOT NULL,
  cliente        TEXT NOT NULL,
  nombre         TEXT,
  ultimo_ts      REAL,
  pausado_hasta  REAL DEFAULT 0,
  pendiente      INTEGER DEFAULT 0,
  PRIMARY KEY (canal, cliente)
);

CREATE TABLE IF NOT EXISTS procesados (
  msg_id TEXT PRIMARY KEY,
  ts     REAL NOT NULL
);
"""


class Conversaciones:
    def __init__(self, ruta: str = "conversaciones.db"):
        self.db = sqlite3.connect(ruta, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(ESQUEMA)
            self.db.commit()

    # ------------------------------------------------------------ duplicados
    def ya_procesado(self, msg_id: Optional[str]) -> bool:
        """Devuelve True si el mensaje ya se procesó; si no, lo marca."""
        if not msg_id:
            return False
        with self.lock:
            cur = self.db.execute("INSERT OR IGNORE INTO procesados VALUES (?, ?)", (msg_id, time.time()))
            self.db.commit()
            return cur.rowcount == 0

    # -------------------------------------------------------------- registro
    def registrar(self, canal: str, cliente: str, direccion: str, texto: str,
                  tipo: str = "", temas: Optional[List[str]] = None, nombre: Optional[str] = None) -> None:
        ahora = time.time()
        with self.lock:
            self.db.execute(
                "INSERT INTO mensajes (canal, cliente, direccion, texto, tipo, temas, ts) VALUES (?,?,?,?,?,?,?)",
                (canal, cliente, direccion, texto, tipo, json.dumps(temas or [], ensure_ascii=False), ahora))
            self.db.execute(
                """INSERT INTO contactos (canal, cliente, nombre, ultimo_ts) VALUES (?,?,?,?)
                   ON CONFLICT(canal, cliente) DO UPDATE SET
                     nombre = COALESCE(excluded.nombre, contactos.nombre),
                     ultimo_ts = CASE WHEN ? = 'entrante' THEN excluded.ultimo_ts ELSE contactos.ultimo_ts END""",
                (canal, cliente, nombre, ahora, direccion))
            self.db.commit()

    def ultimo_entrante(self, canal: str, cliente: str) -> Optional[float]:
        """Fecha del mensaje entrante ANTERIOR al actual (para saber si es sesión nueva)."""
        with self.lock:
            fila = self.db.execute(
                "SELECT ts FROM mensajes WHERE canal=? AND cliente=? AND direccion='entrante' ORDER BY ts DESC LIMIT 1 OFFSET 1",
                (canal, cliente)).fetchone()
        return fila["ts"] if fila else None

    # ------------------------------------------------------- pausa / humano
    def pausar(self, canal: str, cliente: str, horas: float) -> None:
        hasta = time.time() + horas * 3600
        with self.lock:
            self.db.execute(
                """INSERT INTO contactos (canal, cliente, pausado_hasta) VALUES (?,?,?)
                   ON CONFLICT(canal, cliente) DO UPDATE SET pausado_hasta = excluded.pausado_hasta""",
                (canal, cliente, hasta))
            self.db.commit()

    def esta_pausado(self, canal: str, cliente: str) -> bool:
        with self.lock:
            fila = self.db.execute("SELECT pausado_hasta FROM contactos WHERE canal=? AND cliente=?",
                                   (canal, cliente)).fetchone()
        return bool(fila and fila["pausado_hasta"] and fila["pausado_hasta"] > time.time())

    def marcar_pendiente(self, canal: str, cliente: str, valor: bool = True) -> None:
        with self.lock:
            self.db.execute(
                """INSERT INTO contactos (canal, cliente, pendiente) VALUES (?,?,?)
                   ON CONFLICT(canal, cliente) DO UPDATE SET pendiente = excluded.pendiente""",
                (canal, cliente, int(valor)))
            self.db.commit()

    def reactivar(self, canal: str, cliente: str) -> None:
        """El equipo terminó: el bot vuelve a responder y se limpia el pendiente."""
        with self.lock:
            self.db.execute("UPDATE contactos SET pausado_hasta = 0, pendiente = 0 WHERE canal=? AND cliente=?",
                            (canal, cliente))
            self.db.commit()

    # -------------------------------------------------------------- consulta
    def pendientes(self) -> List[Dict]:
        with self.lock:
            filas = self.db.execute(
                """SELECT c.canal, c.cliente, c.nombre, c.ultimo_ts,
                          (SELECT texto FROM mensajes m WHERE m.canal=c.canal AND m.cliente=c.cliente
                             AND m.direccion='entrante' ORDER BY ts DESC LIMIT 1) AS ultimo_mensaje
                   FROM contactos c WHERE c.pendiente = 1 ORDER BY c.ultimo_ts""").fetchall()
        return [dict(f) for f in filas]

    def historial(self, canal: str, cliente: str, limite: int = 50) -> List[Dict]:
        with self.lock:
            filas = self.db.execute(
                "SELECT direccion, texto, tipo, temas, ts FROM mensajes WHERE canal=? AND cliente=? ORDER BY ts DESC LIMIT ?",
                (canal, cliente, limite)).fetchall()
        return [dict(f) for f in reversed(filas)]

    def resumen(self) -> Dict:
        with self.lock:
            fila = self.db.execute(
                """SELECT
                     (SELECT COUNT(*) FROM mensajes WHERE direccion='entrante') AS entrantes,
                     (SELECT COUNT(*) FROM mensajes WHERE direccion='saliente') AS salientes,
                     (SELECT COUNT(*) FROM contactos) AS clientes,
                     (SELECT COUNT(*) FROM contactos WHERE pendiente=1) AS pendientes""").fetchone()
            temas = self.db.execute(
                "SELECT tipo, COUNT(*) n FROM mensajes WHERE direccion='saliente' GROUP BY tipo").fetchall()
        out = dict(fila)
        out["respuestas_por_tipo"] = {t["tipo"]: t["n"] for t in temas}
        return out
