import hashlib
import time


class PacientePruebaViabilidad:
    """Prueba aislada de encapsulamiento POO + protección SHA-256 (Ley N.° 29733)."""

    def __init__(self, dni: str, nombres: str) -> None:
        if len(dni) != 8 or not dni.isdigit():
            raise ValueError("DNI inválido: debe tener 8 dígitos.")
        self.__dni_hash = hashlib.sha256(dni.encode("utf-8")).hexdigest()
        self._dni_enmascarado = f"DNI-****{dni[-4:]}"
        self.nombres = nombres

    @property
    def dni_enmascarado(self) -> str:
        return self._dni_enmascarado

    def obtener_hash(self) -> str:
        return self.__dni_hash


def ejecutar_prueba_viabilidad() -> None:
    inicio = time.perf_counter()

    paciente = PacientePruebaViabilidad("71238923", "Paciente Prueba Chetilla")
    enmascarado = paciente.dni_enmascarado
    digest = paciente.obtener_hash()

    fin = time.perf_counter()
    tiempo_ms = (fin - inicio) * 1000

    assert "71238923" not in enmascarado
    assert len(digest) == 64

    print("=== PRUEBA DE VIABILIDAD TÉCNICA: POO + SHA-256 (LEY 29733) ===")
    print(f"Paciente           : {paciente.nombres}")
    print(f"DNI enmascarado    : {enmascarado}")
    print(f"Hash SHA-256       : {digest[:24]}... (64 chars)")
    print(f"Tiempo de ejecución: {tiempo_ms:.4f} ms")
    print("Resultado          : FUNCIONA (VIABLE - 0 dependencias externas)")


if __name__ == "__main__":
    ejecutar_prueba_viabilidad()