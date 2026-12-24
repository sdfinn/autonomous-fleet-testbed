# Copyright 2026 Mike
# SPDX-License-Identifier: Apache-2.0
"""Home for a mapping run and the file that carries it with a saved map
(nav_fleet/home.py)."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'src/nav_fleet'))

from nav_fleet import home  # noqa: E402


def test_home_while_mapping_is_where_mapping_started():
    assert home.MAPPING_HOME == (0.0, 0.0, 0.0)


def test_home_is_saved_beside_the_map_and_read_back(tmp_path):
    map_yaml = tmp_path / 'some_house.yaml'
    written = home.save_home(map_yaml, note='mapping run 1')
    assert written == tmp_path / 'some_house.home.yaml'
    assert home.load_home(map_yaml) == (0.0, 0.0, 0.0)
    home.save_home(map_yaml, (1.5, -2.0, 1.5708))
    assert home.load_home(map_yaml) == (1.5, -2.0, 1.5708)


def test_a_map_without_a_home_file_is_an_error_not_a_guess(tmp_path):
    with pytest.raises(FileNotFoundError):
        home.load_home(tmp_path / 'no_home.yaml')


@pytest.mark.parametrize('text', ['', 'home: here', 'home: {x: 1, y: 2}',
                                  'home: {x: 1, y: .nan, yaw: 0}', 'home: {x: a, y: 0, yaw: 0}'])
def test_a_home_file_that_does_not_say_where_is_refused(tmp_path, text):
    (tmp_path / 'm.home.yaml').write_text(text)
    with pytest.raises(ValueError):
        home.load_home(tmp_path / 'm.yaml')


def test_a_home_that_is_not_numbers_is_not_written(tmp_path):
    with pytest.raises(ValueError):
        home.save_home(tmp_path / 'm.yaml', (0.0, float('inf'), 0.0))
    assert not (tmp_path / 'm.home.yaml').exists()


def test_nothing_in_the_file_names_this_house():
    """Home while mapping must hold in any house: no coordinates but zero."""
    source = pathlib.Path(home.__file__).read_text()
    assert '1.276' not in source and '4.2' not in source
