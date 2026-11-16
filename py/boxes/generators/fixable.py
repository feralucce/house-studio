#   This program is free software: you can redistribute it and/or modify
#   it under the terms of the GNU General Public License as published by
#   the Free Software Foundation, either version 3 of the License, or
#   (at your option) any later version.
#
#   This program is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#   GNU General Public License for more details.
#
#   You should have received a copy of the GNU General Public License
#   along with this program.  If not, see <http://www.gnu.org/licenses/>.

"""A build error that says which setting to change, so the studio can offer to change it."""


class Fix(ValueError):
    """A ValueError naming the setting that fixes it: `param` (the argument's name), `way` (+1: it needs
    to be bigger, -1: smaller) and, when it is known, the `value` that works."""

    def __init__(self, message, param, way=1, value=None):
        super().__init__(message)
        self.param, self.way, self.value = param, way, value
