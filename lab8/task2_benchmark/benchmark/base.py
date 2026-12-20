"""Общий интерфейс трёх способов доступа к хранилищу."""
from abc import ABC, abstractmethod


class BenchmarkBase(ABC):
    def __init__(self, name):
        self.name = name

    @abstractmethod
    def put(self, key, data):
        """Записать объект и завершить операцию записи."""

    @abstractmethod
    def get(self, key):
        """Прочитать весь объект."""

    @abstractmethod
    def read_range(self, key, offset, length):
        """Прочитать часть объекта."""

    def check_ready(self):
        """Проверка соединения/монтирования вне измеряемого интервала."""
