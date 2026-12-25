-- Fechas en ISO 8601 UTC. Costes en USD; NULL = desconocido, nunca 0.
CREATE TABLE piezas (
  id TEXT PRIMARY KEY,
  tipo TEXT NOT NULL CHECK (tipo IN ('noticia', 'evergreen')),
  pilar TEXT NOT NULL,
  estado TEXT NOT NULL CHECK (estado IN (
    'detectada', 'verificada', 'redactada', 'renderizada', 'revisada', 'pendiente_aprobacion',
    'aprobada', 'programada', 'publicada', 'medida',
    'descartada', 'rechazada', 'caducada', 'fallida', 'retirada')),
  version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
  hecho_id TEXT,
  fuentes TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(fuentes)),
  caption TEXT,
  media_r2 TEXT,
  caduca_en TEXT,
  post_id TEXT,
  coste REAL CHECK (coste IS NULL OR coste >= 0),
  creada_en TEXT NOT NULL,
  actualizada_en TEXT NOT NULL
);
CREATE INDEX piezas_por_estado ON piezas (estado, id);

CREATE TABLE eventos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pieza_id TEXT NOT NULL REFERENCES piezas (id),
  estado_anterior TEXT,
  estado_nuevo TEXT NOT NULL,
  actor TEXT NOT NULL,
  motivo TEXT,
  hash_contenido TEXT NOT NULL,
  coste REAL CHECK (coste IS NULL OR coste >= 0),
  ts TEXT NOT NULL
);
CREATE INDEX eventos_por_pieza ON eventos (pieza_id, id);

-- La auditoría solo crece.
CREATE TRIGGER eventos_sin_update BEFORE UPDATE ON eventos
BEGIN
  SELECT RAISE(ABORT, 'eventos es de solo alta');
END;
CREATE TRIGGER eventos_sin_delete BEFORE DELETE ON eventos
BEGIN
  SELECT RAISE(ABORT, 'eventos es de solo alta');
END;

-- Una fila por intento de publicación, escrita ANTES de llamar al publicador.
-- clave = pieza_id+canal+version
CREATE TABLE publicaciones (
  clave TEXT PRIMARY KEY,
  pieza_id TEXT NOT NULL REFERENCES piezas (id),
  canal TEXT NOT NULL,
  version INTEGER NOT NULL,
  estado TEXT NOT NULL CHECK (estado IN ('reservada', 'confirmada', 'fallida')),
  post_id TEXT,
  creada_en TEXT NOT NULL,
  actualizada_en TEXT NOT NULL
);
CREATE INDEX publicaciones_por_pieza ON publicaciones (pieza_id, estado);
