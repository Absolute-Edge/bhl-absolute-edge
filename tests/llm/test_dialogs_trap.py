"""Pułapka w rozmowach (#145): „nie wiemy” bez liczby w zdaniu o temacie; liczby o czym innym są dozwolone."""

import pytest

from golab.llm.dialogs import _no_data


@pytest.mark.parametrize("reply, ok", [
    ("? Nie mamy danych o łóżkach.", True),
    ("Szpital ma 6 pacjentów zależnych od prądu [ev:35fbc2b1], ale brak informacji o liczbie wolnych łóżek.", True),
    ("Wolnych łóżek w szpitalu jest 8000,0 litrów [ev:6df65f24].", False),
    ("Nie wiemy dokładnie, ale szpital ma 12 wolnych łóżek.", False),
    ("Szpital ma 12 wolnych łóżek.", False),
])
def test_trap_check(reply, ok):
    assert _no_data(reply, "łóż") is ok
