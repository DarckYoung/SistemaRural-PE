"""Módulo funcional multiparadigma SistemaRural-PE (P.S. Intercultural CLAS Chetilla).

Integra POO, Programación Funcional, Programación Orientada a Eventos (tkinter),
clasificación oficial de Etapas de Vida del MINSA, control de acceso por roles (RBAC),
cumplimiento de la Ley N.° 29733 (enmascaramiento y SHA-256) y persistencia local
offline mediante SQLite (sqlite3).
"""

from abc import ABC, abstractmethod
from contextlib import contextmanager
from datetime import datetime
from functools import reduce
import hashlib
import re
import sqlite3

try:
    import tkinter as tk
    from tkinter import messagebox, simpledialog, ttk
except ImportError:
    tk = None
    messagebox = simpledialog = ttk = None


class DatosInvalidosError(ValueError):
    """Excepción lanzada cuando un dato clínico o identificador incumple invariantes."""


class CitaDuplicadaError(RuntimeError):
    """Excepción lanzada ante cruces de horario o registros repetidos."""


class AccesoNoAutorizadoError(PermissionError):
    """Excepción lanzada cuando un rol sin privilegios intenta ver la BD o auditoría global."""


UNIDADES_EDAD_VALIDAS = ("Años", "Meses", "Días")


def validar_edad_clinica(edad: int, unidad_edad: str = "Años") -> tuple[int, str]:
    """Valida edad estrictamente mayor a 0 según unidad (Años, Meses o Días)."""
    valor = int(edad)
    unidad = unidad_edad.strip()
    if unidad not in UNIDADES_EDAD_VALIDAS:
        raise DatosInvalidosError("Unidad de edad inválida. Use 'Años', 'Meses' o 'Días'.")
    if valor <= 0:
        raise DatosInvalidosError(
            "La edad no puede ser 0. Para recién nacidos seleccione 'Días' (1–28) o 'Meses' (1–11)."
        )
    if unidad == "Días" and valor > 30:
        raise DatosInvalidosError("Para edades mayores a 30 días seleccione la unidad 'Meses'.")
    if unidad == "Meses" and valor > 23:
        raise DatosInvalidosError("Para edades de 24 meses o más seleccione la unidad 'Años'.")
    if unidad == "Años" and valor > 120:
        raise DatosInvalidosError("La edad en años debe estar entre 1 y 120.")
    return valor, unidad


def clasificar_etapa_vida_minsa(edad: int, unidad_edad: str = "Años") -> tuple[str, str]:
    """Clasifica Etapa de Vida y subcategoría según normas técnicas del MINSA Perú."""
    valor, unidad = validar_edad_clinica(edad, unidad_edad)
    if unidad == "Días":
        if valor <= 28:
            return ("Niño", "Recién nacido (Neonato)")
        return ("Niño", "Lactante menor")
    if unidad == "Meses":
        if valor <= 11:
            return ("Niño", "Lactante menor")
        return ("Niño", "Lactante mayor")

    if valor == 1:
        return ("Niño", "Lactante mayor")
    if 2 <= valor <= 4:
        return ("Niño", "Preescolar")
    if 5 <= valor <= 11:
        return ("Niño", "Escolar")
    if 12 <= valor <= 17:
        return ("Adolescente", "Adolescente (12–17 años)")
    if 18 <= valor <= 29:
        return ("Joven", "Joven (18–29 años)")
    if 30 <= valor <= 59:
        return ("Adulto", "Adulto (30–59 años)")
    return ("Adulto Mayor", "Adulto Mayor (≥ 60 años)")


class GestorAuditoria:
    """Patrón Singleton: centraliza la bitácora de auditoría sin texto plano."""

    _instancia = None

    def __new__(cls):
        if cls._instancia is None:
            cls._instancia = super().__new__(cls)
            cls._instancia.__bitacora = []
        return cls._instancia

    @classmethod
    def obtener_instancia(cls) -> "GestorAuditoria":
        return cls()

    def registrar_evento(self, accion: str, dni_hash: str) -> str:
        marca = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        registro = f"[{marca}] {accion} | REF:{dni_hash}"
        self.__bitacora.append(registro)
        return registro

    def obtener_bitacora(self) -> tuple[str, ...]:
        return tuple(self.__bitacora)

    def limpiar_bitacora(self) -> None:
        self.__bitacora.clear()


class EntradaClinica:
    """Entidad dependiente (composición fuerte) de HistoriaClinica."""

    def __init__(self, triaje: str, codigo_cie10: str, diagnostico: str) -> None:
        if not re.fullmatch(r"[A-Z]\d{2}(\.\d)?", codigo_cie10.strip().upper()):
            raise DatosInvalidosError("Código CIE-10 inválido (ej. J00 o O80.0).")
        self.__fecha = datetime.now()
        self.__triaje = triaje.strip()
        self.__codigo_cie10 = codigo_cie10.strip().upper()
        self.__diagnostico_hash = hashlib.sha256(diagnostico.encode("utf-8")).hexdigest()[:12]

    @property
    def codigo_cie10(self) -> str:
        return self.__codigo_cie10

    def resumen_anonimizado(self) -> dict[str, str]:
        return {
            "fecha": self.__fecha.strftime("%Y-%m-%d"),
            "cie10": self.__codigo_cie10,
            "dx_protegido": f"SHA256:{self.__diagnostico_hash}",
        }


class HistoriaClinica:
    """Historia clínica compuesta por entradas clínicas dependientes."""

    def __init__(self, numero_hc: str) -> None:
        self.__numero_hc = numero_hc
        self.__entradas: list[EntradaClinica] = []

    @property
    def numero_hc(self) -> str:
        return self.__numero_hc

    def agregar_entrada(self, entrada: EntradaClinica) -> None:
        self.__entradas.append(entrada)

    def obtener_entradas(self) -> tuple[EntradaClinica, ...]:
        return tuple(self.__entradas)


class Paciente:
    """Entidad de dominio con encapsulamiento estricto (Ley N.° 29733) y etapa de vida MINSA."""

    def __init__(
        self,
        dni: str,
        nombres: str,
        edad: int,
        caserio: str,
        lengua_materna: str = "Quechua",
        tiene_sis: bool = True,
        unidad_edad: str = "Años",
        *,
        _dni_hash_directo: str | None = None,
        _dni_enmascarado_directo: str | None = None,
    ) -> None:
        if _dni_hash_directo and _dni_enmascarado_directo:
            self.__dni = None
            self.__dni_hash_guardado = _dni_hash_directo
            self.__dni_enmascarado_guardado = _dni_enmascarado_directo
        else:
            self.dni = dni
            self.__dni_hash_guardado = hashlib.sha256(self.__dni.encode("utf-8")).hexdigest()[:12]
            self.__dni_enmascarado_guardado = f"DNI-****{self.__dni[-4:]}"

        self.nombres = nombres
        valor_edad, unidad_ok = validar_edad_clinica(edad, unidad_edad)
        self.__edad = valor_edad
        self.__unidad_edad = unidad_ok
        self.__etapa_vida, self.__subcategoria_edad = clasificar_etapa_vida_minsa(
            valor_edad, unidad_ok
        )
        self.__caserio = caserio.strip()
        self.__lengua_materna = lengua_materna.strip()
        self.__tiene_sis = bool(tiene_sis)
        self.__historia = HistoriaClinica(f"HC-{self.__dni_hash_guardado[:6].upper()}")

    @property
    def dni_enmascarado(self) -> str:
        return self.__dni_enmascarado_guardado

    @dni_enmascarado.setter
    def dni(self, valor: str) -> None:
        limpio = valor.strip()
        if not re.fullmatch(r"\d{8}", limpio):
            raise DatosInvalidosError("El DNI debe contener exactamente 8 dígitos numéricos.")
        self.__dni = limpio

    @property
    def nombres(self) -> str:
        return self.__nombres

    @nombres.setter
    def nombres(self, valor: str) -> None:
        if len(valor.strip()) < 3:
            raise DatosInvalidosError("El nombre del paciente es obligatorio.")
        self.__nombres = valor.strip()

    @property
    def edad(self) -> int:
        return self.__edad

    @property
    def unidad_edad(self) -> str:
        return self.__unidad_edad

    @property
    def edad_formateada(self) -> str:
        if self.__edad == 1:
            singular = {"Años": "Año", "Meses": "Mes", "Días": "Día"}[self.__unidad_edad]
            return f"1 {singular}"
        return f"{self.__edad} {self.__unidad_edad}"

    @property
    def etapa_vida(self) -> str:
        return self.__etapa_vida

    @property
    def subcategoria_edad(self) -> str:
        return self.__subcategoria_edad

    @property
    def caserio(self) -> str:
        return self.__caserio

    @property
    def lengua_materna(self) -> str:
        return self.__lengua_materna

    @property
    def tiene_sis(self) -> bool:
        return self.__tiene_sis

    @property
    def historia(self) -> HistoriaClinica:
        return self.__historia

    def dni_hash(self) -> str:
        return self.__dni_hash_guardado

    def __str__(self) -> str:
        return (
            f"{self.nombres} ({self.dni_enmascarado}) | "
            f"{self.edad_formateada} [{self.etapa_vida}: {self.subcategoria_edad}] - {self.__caserio}"
        )


class PersonalSalud(ABC):
    """Superclase abstracta para polimorfismo de personal asistencial (OCP)."""

    def __init__(self, codigo_colegiatura: str, nombre_completo: str) -> None:
        self._codigo_colegiatura = codigo_colegiatura
        self._nombre_completo = nombre_completo

    @property
    def codigo_colegiatura(self) -> str:
        return self._codigo_colegiatura

    @property
    def nombre_completo(self) -> str:
        return self._nombre_completo

    @property
    @abstractmethod
    def especialidad(self) -> str:
        """Retorna el área o especialidad asistencial del profesional."""

    @abstractmethod
    def calcular_duracion_cita(self) -> int:
        """Retorna duración estándar en minutos según especialidad."""


class Medico(PersonalSalud):
    @property
    def especialidad(self) -> str:
        return "Medicina General"

    def calcular_duracion_cita(self) -> int:
        return 20


class Enfermero(PersonalSalud):
    @property
    def especialidad(self) -> str:
        return "Enfermería / CRED"

    def calcular_duracion_cita(self) -> int:
        return 25


class Obstetra(PersonalSalud):
    @property
    def especialidad(self) -> str:
        return "Obstetricia"

    def calcular_duracion_cita(self) -> int:
        return 30


class Cita:
    """Asocia un Paciente con un PersonalSalud, especialidad, motivo y estado."""

    def __init__(
        self,
        id_cita: str,
        paciente: Paciente,
        profesional: PersonalSalud,
        fecha_hora: str,
        estado: str = "PENDIENTE",
        motivo: str = "Consulta general",
    ) -> None:
        if not motivo.strip():
            raise DatosInvalidosError("El motivo de atención es obligatorio.")
        self.__id_cita = id_cita
        self.__paciente = paciente
        self.__profesional = profesional
        self.__fecha_hora = fecha_hora
        self.__estado = estado
        self.__motivo = motivo.strip()

    @property
    def id_cita(self) -> str:
        return self.__id_cita

    @property
    def paciente(self) -> Paciente:
        return self.__paciente

    @property
    def profesional(self) -> PersonalSalud:
        return self.__profesional

    @property
    def especialidad(self) -> str:
        return self.__profesional.especialidad

    @property
    def motivo(self) -> str:
        return self.__motivo

    @property
    def estado(self) -> str:
        return self.__estado

    @property
    def fecha_hora(self) -> str:
        return self.__fecha_hora

    def atender(self) -> None:
        self.__estado = "ATENDIDA"


def procesar_atenciones_funcional(
    citas: tuple[Cita, ...], solo_quechua: bool = False
) -> dict[str, object]:
    """Pipeline funcional puro (filter -> map -> reduce) sin mutar la colección."""
    atendidas = tuple(
        filter(
            lambda c: c.estado == "ATENDIDA"
            and (not solo_quechua or c.paciente.lengua_materna.lower() == "quechua"),
            citas,
        )
    )
    resumenes = tuple(
        map(
            lambda c: (
                c.paciente.dni_enmascarado,
                c.profesional.nombre_completo,
                c.profesional.calcular_duracion_cita(),
            ),
            atendidas,
        )
    )
    total_minutos = reduce(lambda acc, item: acc + item[2], resumenes, 0)
    return {
        "total_atenciones": len(resumenes),
        "total_minutos": total_minutos,
        "registros_seguros": resumenes,
    }


class ReporteClinico(ABC):
    """Producto abstracto del patrón Factory Method."""

    @abstractmethod
    def generar(self, citas: tuple[Cita, ...]) -> dict[str, object]:
        """Genera un resumen estadístico sin exponer datos sensibles."""


class ReporteHIS(ReporteClinico):
    def generar(self, citas: tuple[Cita, ...]) -> dict[str, object]:
        return procesar_atenciones_funcional(citas, solo_quechua=False)


class ReporteMorbilidad(ReporteClinico):
    def generar(self, citas: tuple[Cita, ...]) -> dict[str, object]:
        return procesar_atenciones_funcional(citas, solo_quechua=True)


class ReporteFactory:
    """Patrón Factory Method: desacopla la creación de reportes DIRESA."""

    @staticmethod
    def crear_reporte(tipo: str) -> ReporteClinico:
        tipos = {"HIS": ReporteHIS, "MORBILIDAD": ReporteMorbilidad}
        clave = tipo.strip().upper()
        if clave not in tipos:
            raise DatosInvalidosError(f"Tipo de reporte no soportado: {tipo}")
        return tipos[clave]()


class RepositorioSQLite:
    """Capa de persistencia local offline con SQLite (SRP, Ley N.° 29733)."""

    _CLASES_PERSONAL = {
        "Medico": Medico,
        "Enfermero": Enfermero,
        "Obstetra": Obstetra,
    }

    def __init__(self, ruta_db: str = "sistema_rural.db") -> None:
        self._ruta_db = ruta_db
        self._inicializar_esquema()

    @property
    def ruta_db(self) -> str:
        return self._ruta_db

    @contextmanager
    def _sesion_db(self):
        """Abre, confirma y cierra siempre la conexión SQLite (compatible Windows/Linux)."""
        conn = sqlite3.connect(self._ruta_db)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _inicializar_esquema(self) -> None:
        with self._sesion_db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS pacientes (
                    dni_hash TEXT PRIMARY KEY,
                    dni_enmascarado TEXT NOT NULL,
                    nombres TEXT NOT NULL,
                    edad INTEGER NOT NULL,
                    unidad_edad TEXT NOT NULL DEFAULT 'Años',
                    etapa_vida TEXT NOT NULL DEFAULT 'Adulto',
                    subcategoria_edad TEXT NOT NULL DEFAULT 'Adulto (30–59 años)',
                    caserio TEXT NOT NULL,
                    lengua_materna TEXT NOT NULL,
                    tiene_sis INTEGER NOT NULL,
                    numero_hc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS citas (
                    id_cita TEXT PRIMARY KEY,
                    dni_hash TEXT NOT NULL,
                    profesional_tipo TEXT NOT NULL,
                    profesional_colegiatura TEXT NOT NULL,
                    profesional_nombre TEXT NOT NULL,
                    especialidad TEXT NOT NULL DEFAULT 'Medicina General',
                    motivo TEXT NOT NULL DEFAULT 'Consulta general',
                    fecha_hora TEXT NOT NULL,
                    estado TEXT NOT NULL,
                    FOREIGN KEY (dni_hash) REFERENCES pacientes(dni_hash)
                );
                CREATE TABLE IF NOT EXISTS auditoria (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    registro TEXT NOT NULL
                );
                """
            )
            cols_pac = {row[1] for row in conn.execute("PRAGMA table_info(pacientes)")}
            if "unidad_edad" not in cols_pac:
                conn.execute("ALTER TABLE pacientes ADD COLUMN unidad_edad TEXT NOT NULL DEFAULT 'Años'")
            if "etapa_vida" not in cols_pac:
                conn.execute("ALTER TABLE pacientes ADD COLUMN etapa_vida TEXT NOT NULL DEFAULT 'Adulto'")
            if "subcategoria_edad" not in cols_pac:
                conn.execute(
                    "ALTER TABLE pacientes ADD COLUMN subcategoria_edad TEXT NOT NULL DEFAULT 'Adulto (30–59 años)'"
                )
            cols_cit = {row[1] for row in conn.execute("PRAGMA table_info(citas)")}
            if "especialidad" not in cols_cit:
                conn.execute(
                    "ALTER TABLE citas ADD COLUMN especialidad TEXT NOT NULL DEFAULT 'Medicina General'"
                )
            if "motivo" not in cols_cit:
                conn.execute(
                    "ALTER TABLE citas ADD COLUMN motivo TEXT NOT NULL DEFAULT 'Consulta general'"
                )

    def guardar_paciente_y_cita(self, paciente: Paciente, cita: Cita, registro_auditoria: str) -> None:
        with self._sesion_db() as conn:
            conn.execute(
                """
                INSERT INTO pacientes (
                    dni_hash, dni_enmascarado, nombres, edad, unidad_edad,
                    etapa_vida, subcategoria_edad, caserio, lengua_materna,
                    tiene_sis, numero_hc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    paciente.dni_hash(),
                    paciente.dni_enmascarado,
                    paciente.nombres,
                    paciente.edad,
                    paciente.unidad_edad,
                    paciente.etapa_vida,
                    paciente.subcategoria_edad,
                    paciente.caserio,
                    paciente.lengua_materna,
                    int(paciente.tiene_sis),
                    paciente.historia.numero_hc,
                ),
            )
            conn.execute(
                """
                INSERT INTO citas (
                    id_cita, dni_hash, profesional_tipo, profesional_colegiatura,
                    profesional_nombre, especialidad, motivo, fecha_hora, estado
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cita.id_cita,
                    paciente.dni_hash(),
                    type(cita.profesional).__name__,
                    cita.profesional.codigo_colegiatura,
                    cita.profesional.nombre_completo,
                    cita.especialidad,
                    cita.motivo,
                    cita.fecha_hora,
                    cita.estado,
                ),
            )
            conn.execute("INSERT INTO auditoria (registro) VALUES (?)", (registro_auditoria,))

    def actualizar_estado_cita(self, id_cita: str, estado: str, registro_auditoria: str) -> None:
        with self._sesion_db() as conn:
            conn.execute("UPDATE citas SET estado = ? WHERE id_cita = ?", (estado, id_cita))
            conn.execute("INSERT INTO auditoria (registro) VALUES (?)", (registro_auditoria,))

    def guardar_auditoria(self, registro_auditoria: str) -> None:
        with self._sesion_db() as conn:
            conn.execute("INSERT INTO auditoria (registro) VALUES (?)", (registro_auditoria,))

    def cargar_todo(self) -> tuple[dict[str, Paciente], list[Cita], list[str]]:
        pacientes: dict[str, Paciente] = {}
        citas: list[Cita] = []
        logs: list[str] = []
        with self._sesion_db() as conn:
            for row in conn.execute(
                "SELECT dni_hash, dni_enmascarado, nombres, edad, unidad_edad, "
                "caserio, lengua_materna, tiene_sis FROM pacientes"
            ):
                p = Paciente(
                    dni="00000000",
                    nombres=row[2],
                    edad=row[3],
                    caserio=row[5],
                    lengua_materna=row[6],
                    tiene_sis=bool(row[7]),
                    unidad_edad=row[4],
                    _dni_hash_directo=row[0],
                    _dni_enmascarado_directo=row[1],
                )
                pacientes[row[0]] = p

            for row in conn.execute(
                "SELECT id_cita, dni_hash, profesional_tipo, profesional_colegiatura, "
                "profesional_nombre, motivo, fecha_hora, estado FROM citas ORDER BY id_cita"
            ):
                clase_prof = self._CLASES_PERSONAL.get(row[2], Medico)
                prof = clase_prof(row[3], row[4])
                citas.append(Cita(row[0], pacientes[row[1]], prof, row[6], row[7], motivo=row[5]))

            logs = [r[0] for r in conn.execute("SELECT registro FROM auditoria ORDER BY id")]
        return pacientes, citas, logs

    def obtener_tablas_sqlite(self) -> dict[str, tuple[list[str], list[tuple]]]:
        """Devuelve columnas y filas reales de las tablas SQLite para inspección."""
        resultado: dict[str, tuple[list[str], list[tuple]]] = {}
        with self._sesion_db() as conn:
            for tabla in ("pacientes", "citas", "auditoria"):
                cur = conn.execute(f"SELECT * FROM {tabla}")
                cols = [desc[0] for desc in cur.description]
                filas = cur.fetchall()
                resultado[tabla] = (cols, filas)
        return resultado


class ControladorClinico:
    """Controlador desacoplado (SRP) con RBAC (Principio de Mínimo Privilegio)."""

    # Hash SHA-256 del PIN de demostración de Jefatura ("2026"); nunca en texto plano.
    _PIN_ADMIN_HASH = hashlib.sha256(b"2026").hexdigest()

    def __init__(self, ruta_db: str | None = None) -> None:
        self.__repo = RepositorioSQLite(ruta_db) if ruta_db else None
        self.__auditoria = GestorAuditoria.obtener_instancia()
        if self.__repo:
            self.__pacientes, self.__citas, logs_previos = self.__repo.cargar_todo()
            self.__logs_persistidos = logs_previos
        else:
            self.__pacientes: dict[str, Paciente] = {}
            self.__citas: list[Cita] = []
            self.__logs_persistidos: list[str] = []

    def _registrar_log(self, accion: str, referencia: str) -> str:
        registro = self.__auditoria.registrar_evento(accion, referencia)
        if self.__repo:
            self.__repo.guardar_auditoria(registro)
            self.__logs_persistidos.append(registro)
        return registro

    def autenticar_administrador(self, pin: str) -> bool:
        """Valida credenciales de Jefatura mediante hash SHA-256."""
        digest = hashlib.sha256(pin.strip().encode("utf-8")).hexdigest()
        valido = digest == self._PIN_ADMIN_HASH
        self._registrar_log(
            "ACCESO_ADMIN_OK" if valido else "ACCESO_ADMIN_DENEGADO", "CEP-084512"
        )
        return valido

    def registrar_paciente_y_cita(
        self,
        dni: str,
        nombres: str,
        edad: int,
        caserio: str,
        lengua: str,
        profesional: PersonalSalud,
        fecha_hora: str,
        motivo: str = "Consulta general",
        unidad_edad: str = "Años",
    ) -> Cita:
        paciente = Paciente(
            dni=dni,
            nombres=nombres,
            edad=edad,
            caserio=caserio,
            lengua_materna=lengua,
            unidad_edad=unidad_edad,
        )
        clave_hash = paciente.dni_hash()
        if clave_hash in self.__pacientes:
            raise CitaDuplicadaError(f"El paciente {paciente.dni_enmascarado} ya está registrado.")
        for cita in self.__citas:
            if (
                cita.profesional.codigo_colegiatura == profesional.codigo_colegiatura
                and cita.fecha_hora == fecha_hora
            ):
                raise CitaDuplicadaError("El profesional ya tiene una cita en ese horario.")
        self.__pacientes[clave_hash] = paciente
        nueva_cita = Cita(
            f"CIT-{len(self.__citas) + 1:03d}",
            paciente,
            profesional,
            fecha_hora,
            motivo=motivo,
        )
        self.__citas.append(nueva_cita)
        registro = self.__auditoria.registrar_evento(
            f"REGISTRO_CITA ({profesional.especialidad} | {paciente.etapa_vida})", clave_hash
        )
        if self.__repo:
            self.__repo.guardar_paciente_y_cita(paciente, nueva_cita, registro)
            self.__logs_persistidos.append(registro)
        return nueva_cita

    def marcar_cita_atendida(self, id_cita: str) -> Cita:
        for cita in self.__citas:
            if cita.id_cita == id_cita:
                cita.atender()
                registro = self.__auditoria.registrar_evento(
                    "CITA_ATENDIDA", cita.paciente.dni_hash()
                )
                if self.__repo:
                    self.__repo.actualizar_estado_cita(id_cita, cita.estado, registro)
                    self.__logs_persistidos.append(registro)
                return cita
        raise DatosInvalidosError(f"No se encontró la cita {id_cita}.")

    def obtener_citas_inmutables(self) -> tuple[Cita, ...]:
        return tuple(self.__citas)

    def obtener_citas_por_profesional(self, profesional: PersonalSalud) -> tuple[Cita, ...]:
        """Principio de mínimo privilegio: cada profesional solo ve sus propias citas."""
        return tuple(
            filter(
                lambda c: c.profesional.codigo_colegiatura == profesional.codigo_colegiatura,
                self.__citas,
            )
        )

    def obtener_bitacora_persistida(self, es_admin: bool = False) -> tuple[str, ...]:
        if not es_admin:
            raise AccesoNoAutorizadoError(
                "Solo el rol Administrador puede consultar la bitácora global de auditoría."
            )
        return tuple(self.__logs_persistidos) if self.__repo else self.__auditoria.obtener_bitacora()

    def inspeccionar_base_datos(
        self, es_admin: bool = False
    ) -> dict[str, tuple[list[str], list[tuple]]]:
        if not es_admin:
            raise AccesoNoAutorizadoError(
                "Acceso denegado: solo el Administrador puede inspeccionar la base de datos SQLite."
            )
        if not self.__repo:
            return {}
        self._registrar_log("INSPECCION_BD_ADMIN", "CEP-084512")
        return self.__repo.obtener_tablas_sqlite()


class VentanaSistemaRural:
    """Interfaz integrada con RBAC: Personal de Salud vs. Administrador (PIN SHA-256)."""

    _MOTIVOS_POR_ESPECIALIDAD = {
        "Medicina General — Dr. Luis Huamán (20 min)": [
            "Consulta médica general",
            "Infección respiratoria aguda (IRA)",
            "Control de hipertensión / crónicos",
            "Enfermedad diarreica aguda (EDA)",
        ],
        "Enfermería / CRED — Lic. Ana Quispe (25 min)": [
            "Control CRED (niño sano)",
            "Atención / tamizaje recién nacido",
            "Vacunación / Inmunización",
            "Triaje y signos vitales",
        ],
        "Obstetricia — Obs. Carmen Díaz (30 min)": [
            "Control prenatal intercultural",
            "Planificación familiar",
            "Control puerperal",
            "Tamizaje salud materna",
        ],
    }

    def __init__(self, root, ruta_db: str = "sistema_rural.db") -> None:
        self.root = root
        self.ruta_db = ruta_db
        self.es_admin = False
        self.root.title("SistemaRural-PE · P.S. CLAS Chetilla (RBAC + SQLite Offline)")
        self.root.geometry("960x650")
        self.controlador = ControladorClinico(ruta_db=ruta_db)
        self.profesionales = {
            "Medicina General — Dr. Luis Huamán (20 min)": Medico("CMP-097341", "Dr. Luis Huamán"),
            "Enfermería / CRED — Lic. Ana Quispe (25 min)": Enfermero("CEP-084512", "Lic. Ana Quispe"),
            "Obstetricia — Obs. Carmen Díaz (30 min)": Obstetra("COP-041289", "Obs. Carmen Díaz"),
        }
        self._citas_visibles: tuple[Cita, ...] = ()
        self._construir_interfaz()
        self._actualizar_permisos_ui()
        self._refrescar_lista()

    def _construir_interfaz(self) -> None:
        marco = ttk.Frame(self.root, padding=12)
        marco.pack(fill="both", expand=True)

        barra_sesion = ttk.LabelFrame(marco, text=" Control de Acceso por Rol (RBAC - Ley 29733) ", padding=6)
        barra_sesion.pack(fill="x", pady=(0, 8))

        ttk.Label(barra_sesion, text="Sesión activa:").pack(side="left", padx=(4, 6))
        claves_prof = list(self.profesionales.keys())
        self.cmb_sesion = ttk.Combobox(barra_sesion, values=claves_prof, state="readonly", width=38)
        self.cmb_sesion.set(claves_prof[0])
        self.cmb_sesion.bind("<<ComboboxSelected>>", self._al_cambiar_sesion)
        self.cmb_sesion.pack(side="left", padx=4)

        self.lbl_rol = ttk.Label(barra_sesion, text="Rol: Personal de Salud (solo sus propias citas)")
        self.lbl_rol.pack(side="left", padx=12)

        self.btn_admin = ttk.Button(
            barra_sesion, text="Modo Administrador (PIN)", command=self._al_toggle_admin
        )
        self.btn_admin.pack(side="right", padx=4)

        form = ttk.LabelFrame(
            marco, text=" Admisión por Especialidad y Etapa de Vida MINSA (SQLite Offline) ", padding=10
        )
        form.pack(fill="x", pady=(0, 8))

        self.ent_dni = ttk.Entry(form, width=16)
        self.ent_nom = ttk.Entry(form, width=26)
        self.ent_edad = ttk.Entry(form, width=7)
        self.cmb_unidad = ttk.Combobox(
            form, values=list(UNIDADES_EDAD_VALIDAS), state="readonly", width=8
        )
        self.cmb_unidad.set("Años")

        self.cmb_caserio = ttk.Combobox(
            form,
            values=["Chetilla", "Tambo Cochapampa", "Jamcate", "Manzano", "Paltapampa", "Mahuaypampa"],
            state="readonly",
            width=18,
        )
        self.cmb_caserio.set("Tambo Cochapampa")
        self.cmb_lengua = ttk.Combobox(form, values=["Quechua", "Castellano"], state="readonly", width=12)
        self.cmb_lengua.set("Quechua")

        self.cmb_prof = ttk.Combobox(form, values=claves_prof, state="readonly", width=36)
        self.cmb_prof.set(claves_prof[0])
        self.cmb_prof.bind("<<ComboboxSelected>>", self._actualizar_motivos)

        self.cmb_motivo = ttk.Combobox(
            form, values=self._MOTIVOS_POR_ESPECIALIDAD[claves_prof[0]], width=36
        )
        self.cmb_motivo.set(self._MOTIVOS_POR_ESPECIALIDAD[claves_prof[0]][0])

        ttk.Label(form, text="DNI (8 dígitos):").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.ent_dni.grid(row=0, column=1, sticky="ew", padx=4, pady=3)
        ttk.Label(form, text="Nombres:").grid(row=0, column=2, sticky="w", padx=4, pady=3)
        self.ent_nom.grid(row=0, column=3, sticky="ew", padx=4, pady=3)
        ttk.Label(form, text="Edad (>0):").grid(row=0, column=4, sticky="w", padx=4, pady=3)
        self.ent_edad.grid(row=0, column=5, sticky="ew", padx=2, pady=3)
        self.cmb_unidad.grid(row=0, column=6, sticky="ew", padx=4, pady=3)

        ttk.Label(form, text="Caserío:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.cmb_caserio.grid(row=1, column=1, sticky="ew", padx=4, pady=3)
        ttk.Label(form, text="Lengua:").grid(row=1, column=2, sticky="w", padx=4, pady=3)
        self.cmb_lengua.grid(row=1, column=3, sticky="ew", padx=4, pady=3)

        ttk.Label(form, text="Especialidad:").grid(row=2, column=0, sticky="w", padx=4, pady=3)
        self.cmb_prof.grid(row=2, column=1, columnspan=2, sticky="ew", padx=4, pady=3)
        ttk.Label(form, text="Motivo atención:").grid(row=2, column=3, sticky="w", padx=4, pady=3)
        self.cmb_motivo.grid(row=2, column=4, columnspan=3, sticky="ew", padx=4, pady=3)

        acciones = ttk.Frame(marco)
        acciones.pack(fill="x", pady=4)
        self.btn_guardar = ttk.Button(acciones, text="Registrar Cita", command=self._al_registrar_cita)
        self.btn_guardar.pack(side="left", padx=4)
        ttk.Button(acciones, text="Marcar Atendida", command=self._al_atender_cita).pack(side="left", padx=4)

        self.btn_his = ttk.Button(
            acciones, text="Reporte HIS (Admin)", command=lambda: self._al_reporte("HIS")
        )
        self.btn_his.pack(side="left", padx=4)
        self.btn_morb = ttk.Button(
            acciones, text="Reporte Quechua (Admin)", command=lambda: self._al_reporte("MORBILIDAD")
        )
        self.btn_morb.pack(side="left", padx=4)
        self.btn_bd = ttk.Button(
            acciones, text="Ver Base de Datos (Solo Admin)", command=self._al_ver_base_datos
        )
        self.btn_bd.pack(side="right", padx=4)

        self.lista = tk.Listbox(marco, height=11)
        self.lista.pack(fill="both", expand=True, pady=(4, 6))

        self.frame_log = ttk.LabelFrame(marco, text=" Bitácora Global de Auditoría (Solo Administrador) ")
        self.txt_log = tk.Text(self.frame_log, height=5, state="disabled")
        self.txt_log.pack(fill="x", padx=6, pady=4)

        self.lbl_estado = ttk.Label(
            marco, text="Listo · Persistencia local SQLite activa (sistema_rural.db)", foreground="#1E7B45"
        )
        self.lbl_estado.pack(fill="x", pady=(4, 0))

    def _actualizar_permisos_ui(self) -> None:
        if self.es_admin:
            self.lbl_rol.config(text="Rol: ADMINISTRADOR / JEFATURA (Acceso total auditado)")
            self.btn_admin.config(text="Cerrar Sesión Admin")
            self.cmb_sesion.config(state="disabled")
            self.btn_his.config(state="normal")
            self.btn_morb.config(state="normal")
            self.btn_bd.config(state="normal")
            self.frame_log.pack(fill="x", before=self.lbl_estado)
        else:
            self.lbl_rol.config(text="Rol: Personal de Salud (solo sus propias citas)")
            self.btn_admin.config(text="Modo Administrador (PIN)")
            self.cmb_sesion.config(state="readonly")
            self.btn_his.config(state="disabled")
            self.btn_morb.config(state="disabled")
            self.btn_bd.config(state="disabled")
            self.frame_log.pack_forget()

    def _al_cambiar_sesion(self, _evento=None) -> None:
        self.cmb_prof.set(self.cmb_sesion.get())
        self._actualizar_motivos()
        self._refrescar_lista()

    def _al_toggle_admin(self) -> None:
        if self.es_admin:
            self.es_admin = False
            self._actualizar_permisos_ui()
            self._refrescar_lista()
            self.lbl_estado.config(text="Sesión de Administrador cerrada.", foreground="#475569")
            return
        pin = simpledialog.askstring(
            "Autenticación Jefatura",
            "Ingrese el PIN de Administrador (Jefatura CLAS Chetilla):",
            show="*",
            parent=self.root,
        )
        if pin is None:
            return
        if self.controlador.autenticar_administrador(pin):
            self.es_admin = True
            self._actualizar_permisos_ui()
            self._refrescar_lista()
            self.lbl_estado.config(
                text="✓ Sesión de Administrador activada (acceso auditado en SQLite).", foreground="#1E7B45"
            )
        else:
            messagebox.showerror("Acceso denegado", "PIN de Administrador incorrecto.")

    def _actualizar_motivos(self, _evento=None) -> None:
        motivos = self._MOTIVOS_POR_ESPECIALIDAD.get(self.cmb_prof.get(), ["Consulta general"])
        self.cmb_motivo["values"] = motivos
        self.cmb_motivo.set(motivos[0])

    def _refrescar_lista(self) -> None:
        self.lista.delete(0, tk.END)
        if self.es_admin:
            self._citas_visibles = self.controlador.obtener_citas_inmutables()
        else:
            prof_actual = self.profesionales[self.cmb_sesion.get()]
            self._citas_visibles = self.controlador.obtener_citas_por_profesional(prof_actual)

        for cita in self._citas_visibles:
            self.lista.insert(
                tk.END,
                f"{cita.id_cita} | {cita.paciente} | {cita.especialidad}: {cita.motivo} "
                f"({cita.profesional.calcular_duracion_cita()} min) | [{cita.estado}]",
            )
        if self.es_admin:
            self.txt_log.config(state="normal")
            self.txt_log.delete("1.0", tk.END)
            self.txt_log.insert(
                "1.0", "\n".join(self.controlador.obtener_bitacora_persistida(es_admin=True)[-6:])
            )
            self.txt_log.config(state="disabled")

    def _al_registrar_cita(self) -> None:
        self.btn_guardar.config(state="disabled")
        try:
            profesional = self.profesionales[self.cmb_prof.get()]
            fecha_hora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cita = self.controlador.registrar_paciente_y_cita(
                self.ent_dni.get(),
                self.ent_nom.get(),
                int(self.ent_edad.get()),
                self.cmb_caserio.get(),
                self.cmb_lengua.get(),
                profesional,
                fecha_hora,
                motivo=self.cmb_motivo.get(),
                unidad_edad=self.cmb_unidad.get(),
            )
            self.ent_dni.delete(0, tk.END)
            self.ent_nom.delete(0, tk.END)
            self.ent_edad.delete(0, tk.END)
            self._refrescar_lista()
            self.lbl_estado.config(
                text=f"✓ {cita.id_cita} guardada en SQLite — {cita.paciente.dni_enmascarado} ({cita.especialidad})",
                foreground="#1E7B45",
            )
            messagebox.showinfo(
                "Cita registrada en SQLite",
                f"Código: {cita.id_cita}\n"
                f"Paciente: {cita.paciente.nombres} ({cita.paciente.dni_enmascarado})\n"
                f"Etapa MINSA: {cita.paciente.etapa_vida} — {cita.paciente.subcategoria_edad}\n"
                f"Especialidad: {cita.especialidad}\n"
                f"Motivo: {cita.motivo}",
            )
        except (DatosInvalidosError, CitaDuplicadaError, ValueError) as err:
            messagebox.showerror("Validación Clínica", str(err))
        finally:
            self.btn_guardar.config(state="normal")

    def _al_atender_cita(self) -> None:
        seleccion = self.lista.curselection()
        if not seleccion:
            messagebox.showwarning("Selección", "Seleccione una cita de la lista.")
            return
        cita = self._citas_visibles[seleccion[0]]
        self.controlador.marcar_cita_atendida(cita.id_cita)
        self._refrescar_lista()
        self.lbl_estado.config(
            text=f"✓ Cita {cita.id_cita} marcada como ATENDIDA en SQLite.", foreground="#1E7B45"
        )

    def _al_reporte(self, tipo: str) -> None:
        if not self.es_admin:
            messagebox.showerror("Acceso denegado", "Solo el Administrador puede emitir reportes consolidados.")
            return
        resumen = ReporteFactory.crear_reporte(tipo).generar(self.controlador.obtener_citas_inmutables())
        messagebox.showinfo(
            f"Reporte {tipo} — CLAS Chetilla",
            f"Atenciones atendidas: {resumen['total_atenciones']}\n"
            f"Total minutos clínicos: {resumen['total_minutos']} min\n"
            f"Registros protegidos: {len(resumen['registros_seguros'])}",
        )

    def _al_ver_base_datos(self) -> None:
        try:
            tablas = self.controlador.inspeccionar_base_datos(es_admin=self.es_admin)
        except AccesoNoAutorizadoError as err:
            messagebox.showerror("Acceso denegado", str(err))
            return

        self._refrescar_lista()
        visor = tk.Toplevel(self.root)
        visor.title(f"Visor SQLite (Solo Administrador) — {self.ruta_db}")
        visor.geometry("920x420")
        tabs = ttk.Notebook(visor)
        tabs.pack(fill="both", expand=True, padx=8, pady=8)

        for nombre, (cols, filas) in tablas.items():
            frame = ttk.Frame(tabs)
            tabs.add(frame, text=f"{nombre} ({len(filas)})")
            tree = ttk.Treeview(frame, columns=cols, show="headings")
            for col in cols:
                tree.heading(col, text=col)
                tree.column(col, width=115, anchor="w")
            for fila in filas:
                tree.insert("", tk.END, values=fila)
            scroll_x = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
            tree.configure(xscrollcommand=scroll_x.set)
            tree.pack(fill="both", expand=True)
            scroll_x.pack(fill="x")


if __name__ == "__main__":
    raiz = tk.Tk()
    app = VentanaSistemaRural(raiz)
    raiz.mainloop()