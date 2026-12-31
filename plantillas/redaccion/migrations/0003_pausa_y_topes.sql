-- Interruptor de emergencia: una sola fila. Sin fila no se publica.
CREATE TABLE control (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  pausa INTEGER NOT NULL CHECK (pausa IN (0, 1))
);
INSERT INTO control (id, pausa) VALUES (1, 0);

-- Auditoría de la pausa, de solo alta (`eventos` exige una pieza).
CREATE TABLE control_eventos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pausa INTEGER NOT NULL CHECK (pausa IN (0, 1)),
  actor TEXT NOT NULL,
  motivo TEXT,
  ts TEXT NOT NULL
);
CREATE TRIGGER control_eventos_sin_update BEFORE UPDATE ON control_eventos
BEGIN
  SELECT RAISE(ABORT, 'control_eventos es de solo alta');
END;
CREATE TRIGGER control_eventos_sin_delete BEFORE DELETE ON control_eventos
BEGIN
  SELECT RAISE(ABORT, 'control_eventos es de solo alta');
END;

CREATE INDEX publicaciones_por_canal ON publicaciones (canal, creada_en);
