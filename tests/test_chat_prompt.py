import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chat import SYSTEM


def test_agronom_explains_remote_sensing_indices_correctly():
    assert "NDMI" in SYSTEM
    assert "bevosita tuproq namligi" in SYSTEM
    assert "NDVI" in SYSTEM
    assert "o'simlik qoplami" in SYSTEM


def test_satellite_indices_are_not_ec_or_confirmed_salinity():
    assert "EC (dS/m)" in SYSTEM
    assert "universal sho'rlanish chegaralariga ega" in SYSTEM
    assert "sho'rlanish darajasini tasdiqlangan deb aytma" in SYSTEM


def test_leaching_requires_soil_and_water_measurements():
    assert "tuproq EC" in SYSTEM
    assert "sug'orish suvi EC" in SYSTEM
    assert "drenaj" in SYSTEM
    assert "aniq miqdor aytma" in SYSTEM
