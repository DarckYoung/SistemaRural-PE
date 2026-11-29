"""Suite de pruebas automatizadas (unittest) para SistemaRural-PE con SQLite, MINSA y RBAC."""

from contextlib import closing
import os
import sqlite3
import tempfile
import unittest

from sistema_rural_pe import (
    AccesoNoAutorizadoError,
    Cita,
    CitaDuplicadaError,
    ControladorClinico,
    DatosInvalidosError,
    Enfermero,
    EntradaClinica,
    GestorAuditoria,
    Medico,
    Obstetra,
    Paciente,
    ReporteFactory,
    clasificar_etapa_vida_minsa,
)


class TestSistemaRural(unittest.TestCase):
    def test_encapsulamiento_y_proteccion_ley_29733(self):
        paciente = Paciente("71458923", "Rosa Quispe", 34, "Cochapampa", "Quechua")
        self.assertEqual(paciente.dni_enmascarado, "DNI-****8923")
        self.assertNotIn("71458923", str(paciente))
        with self.assertRaises(DatosInvalidosError):
            Paciente("123", "Juan", 25, "Chetilla")

    def test_edad_sin_cero_y_etapas_vida_minsa(self):
        with self.assertRaises(DatosInvalidosError):
            Paciente("71458923", "Bebé Prueba", 0, "Chetilla", unidad_edad="Años")
        self.assertEqual(clasificar_etapa_vida_minsa(12, "Días"), ("Niño", "Recién nacido (Neonato)"))
        self.assertEqual(clasificar_etapa_vida_minsa(6, "Meses"), ("Niño", "Lactante menor"))
        self.assertEqual(clasificar_etapa_vida_minsa(1, "Años"), ("Niño", "Lactante mayor"))
        self.assertEqual(clasificar_etapa_vida_minsa(4, "Años"), ("Niño", "Preescolar"))
        self.assertEqual(clasificar_etapa_vida_minsa(9, "Años"), ("Niño", "Escolar"))
        self.assertEqual(clasificar_etapa_vida_minsa(15, "Años")[0], "Adolescente")
        self.assertEqual(clasificar_etapa_vida_minsa(24, "Años")[0], "Joven")
        self.assertEqual(clasificar_etapa_vida_minsa(45, "Años")[0], "Adulto")
        self.assertEqual(clasificar_etapa_vida_minsa(68, "Años")[0], "Adulto Mayor")

    def test_polimorfismo_personal_y_composicion_historia(self):
        self.assertEqual(Medico("CMP-1", "Dr. A").calcular_duracion_cita(), 20)
        self.assertEqual(Enfermero("CEP-2", "Lic. B").calcular_duracion_cita(), 25)
        self.assertEqual(Obstetra("COP-3", "Obs. C").calcular_duracion_cita(), 30)
        paciente = Paciente("42891034", "María Chilón", 28, "Jamcate")
        entrada = EntradaClinica("PA 110/70", "O80.0", "Control prenatal normal")
        paciente.historia.agregar_entrada(entrada)
        self.assertEqual(len(paciente.historia.obtener_entradas()), 1)
        self.assertNotIn("Control prenatal", str(entrada.resumen_anonimizado()))

    def test_singleton_factory_y_pipeline_funcional_inmutable(self):
        self.assertIs(GestorAuditoria.obtener_instancia(), GestorAuditoria.obtener_instancia())
        p1 = Paciente("75120984", "Lucía Mantilla", 40, "Manzano", "Quechua")
        p2 = Paciente("41029384", "Carlos Pérez", 52, "Chetilla", "Castellano")
        c1 = Cita("C1", p1, Obstetra("COP-3", "Obs. C"), "2026-11-13 08:00")
        c2 = Cita("C2", p2, Medico("CMP-1", "Dr. A"), "2026-11-13 08:30")
        c1.atender()
        c2.atender()
        lote = (c1, c2)
        reporte = ReporteFactory.crear_reporte("MORBILIDAD").generar(lote)
        self.assertEqual(reporte["total_atenciones"], 1)
        self.assertEqual(reporte["total_minutos"], 30)
        self.assertEqual(len(lote), 2)

    def test_controlador_impide_duplicidad_dni(self):
        ctrl = ControladorClinico()
        med = Medico("CMP-097341", "Dr. Huamán")
        ctrl.registrar_paciente_y_cita(
            "70998877", "Ana Rojas", 29, "Paltapampa", "Quechua", med, "09:00"
        )
        with self.assertRaises(CitaDuplicadaError):
            ctrl.registrar_paciente_y_cita(
                "70998877", "Ana Rojas", 29, "Paltapampa", "Quechua", med, "09:30"
            )

    def test_persistencia_sqlite_y_cero_dni_en_claro(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta_db = os.path.join(tmp, "chetilla_test.db")
            ctrl1 = ControladorClinico(ruta_db=ruta_db)
            cita = ctrl1.registrar_paciente_y_cita(
                "71234567",
                "Mateo Quispe",
                15,
                "Mahuaypampa",
                "Quechua",
                Enfermero("CEP-084512", "Lic. Ana Quispe"),
                "2026-11-28 10:00",
                motivo="Atención / tamizaje recién nacido",
                unidad_edad="Días",
            )
            ctrl1.marcar_cita_atendida(cita.id_cita)

            ctrl2 = ControladorClinico(ruta_db=ruta_db)
            citas_recargadas = ctrl2.obtener_citas_inmutables()
            self.assertEqual(len(citas_recargadas), 1)
            self.assertEqual(citas_recargadas[0].estado, "ATENDIDA")
            self.assertEqual(citas_recargadas[0].especialidad, "Enfermería / CRED")
            self.assertEqual(citas_recargadas[0].paciente.etapa_vida, "Niño")
            self.assertEqual(
                citas_recargadas[0].paciente.subcategoria_edad, "Recién nacido (Neonato)"
            )
            self.assertEqual(citas_recargadas[0].paciente.dni_enmascarado, "DNI-****4567")

            with closing(sqlite3.connect(ruta_db)) as conn:
                volcado = " ".join(
                    str(fila)
                    for tabla in ("pacientes", "citas", "auditoria")
                    for fila in conn.execute(f"SELECT * FROM {tabla}")
                )
            self.assertNotIn("71234567", volcado)

    def test_rbac_personal_vs_administrador(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta_db = os.path.join(tmp, "rbac_test.db")
            ctrl = ControladorClinico(ruta_db=ruta_db)
            med = Medico("CMP-097341", "Dr. Luis Huamán")
            obs = Obstetra("COP-041289", "Obs. Carmen Díaz")

            ctrl.registrar_paciente_y_cita(
                "71112222", "Carlos Vigo", 45, "Chetilla", "Castellano", med, "08:00"
            )
            ctrl.registrar_paciente_y_cita(
                "73334444", "Elena Cruz", 26, "Jamcate", "Quechua", obs, "08:30",
                motivo="Control prenatal intercultural",
            )

            self.assertEqual(len(ctrl.obtener_citas_por_profesional(med)), 1)
            self.assertEqual(len(ctrl.obtener_citas_por_profesional(obs)), 1)

            with self.assertRaises(AccesoNoAutorizadoError):
                ctrl.inspeccionar_base_datos(es_admin=False)
            with self.assertRaises(AccesoNoAutorizadoError):
                ctrl.obtener_bitacora_persistida(es_admin=False)

            self.assertFalse(ctrl.autenticar_administrador("0000"))
            self.assertTrue(ctrl.autenticar_administrador("2026"))
            tablas = ctrl.inspeccionar_base_datos(es_admin=True)
            self.assertIn("pacientes", tablas)
            self.assertEqual(len(tablas["pacientes"][1]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)