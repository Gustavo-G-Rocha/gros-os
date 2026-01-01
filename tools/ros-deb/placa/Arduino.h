// O mínimo da API do Arduino para rodar o programa de placa do GROS numa placa simulada (testar-placa.sh).
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <time.h>
#define OUTPUT 1
#define HIGH 1
#define LOW 0
#define LED_BUILTIN 13
unsigned long millis();
unsigned long micros();
void delay(unsigned long ms);
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
struct Porta {
  unsigned long prazo = 1000;
  void begin(unsigned long);
  void end() {}
  void setTimeout(unsigned long ms) { prazo = ms; }
  size_t write(const uint8_t *dados, size_t n);
  size_t readBytes(char *destino, size_t n);
};
extern Porta Serial;
