CREATE TABLE revisiones (
  pieza_id TEXT NOT NULL REFERENCES piezas (id),
  version INTEGER NOT NULL,
  nota TEXT CHECK (nota IS NULL OR json_valid(nota)),
  avisos TEXT NOT NULL CHECK (json_valid(avisos)),
  modelo TEXT,
  coste REAL CHECK (coste IS NULL OR coste >= 0),
  fecha TEXT NOT NULL,
  fallo_visual INTEGER NOT NULL CHECK (fallo_visual IN (0, 1)),
  PRIMARY KEY (pieza_id, version)
);
