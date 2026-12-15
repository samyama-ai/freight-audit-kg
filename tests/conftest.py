import pytest

from tests import fixture_data

SEED = 7
SCALE = 0.25


def build_fixture(seed: int = SEED, scale: float = SCALE):
    """The real layer from the fixture, plus the generated layer. Returns (nodes, edges, key)."""
    from etl import generate, real_layer

    real, areas, weeks = real_layer.build(zcta_rows=fixture_data.zcta_rows(),
                                          diesel=fixture_data.diesel(),
                                          jet=fixture_data.jet())
    nodes, edges, key = generate.generate(areas, weeks, seed=seed, scale=scale)
    return real + nodes, edges, key


@pytest.fixture(scope="session")
def built():
    return build_fixture()
