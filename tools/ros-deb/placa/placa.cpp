// Placa simulada: Cortex-M3 "mps2-an385" do QEMU. Partida, relógio (SysTick) e a porta serial (UART CMSDK), sem sistema.
#include "Arduino.h"

#define REG(e) (*(volatile uint32_t *)(e))
#define UART_DADO REG(0x40004000)
#define UART_ESTADO REG(0x40004004)      // bit 0: saída cheia; bit 1: chegou byte
static const uint32_t MHZ = 25;

extern "C" {
extern uint32_t _topo, _dados_rom, _dados, _fim_dados, _bss, _fim_bss;
void _init() {}
static volatile uint32_t ms;
static void relogio() { ms = ms + 1; }
static void parado() { for (;;) {} }
static void partida();
__attribute__((section(".vetores"), used)) void (*const vetores[16])() = {
    (void (*)()) & _topo, partida, parado, parado, parado, parado, parado, nullptr,
    nullptr, nullptr, nullptr, parado, parado, nullptr, parado, relogio};
}

void setup();
void loop();
static void partida() {
  for (uint32_t *o = &_dados_rom, *d = &_dados; d < &_fim_dados;) *d++ = *o++;
  for (uint32_t *d = &_bss; d < &_fim_bss;) *d++ = 0;
  Serial.prazo = 1000;                   // sem construtores globais aqui
  REG(0xE000E014) = MHZ * 1000 - 1;      // SysTick a cada 1 ms
  REG(0xE000E018) = 0;
  REG(0xE000E010) = 7;
  setup();
  for (;;) loop();
}

unsigned long millis() { return ms; }
unsigned long micros() {
  uint32_t antes, resto;
  do { antes = ms; resto = REG(0xE000E018); } while (antes != ms);
  return antes * 1000 + (MHZ * 1000 - 1 - resto) / MHZ;
}
void delay(unsigned long quanto) { for (uint32_t t = ms; ms - t < quanto;) {} }

Porta Serial;
void Porta::begin(unsigned long) {
  REG(0x40004010) = 16;                  // divisor: o QEMU só exige que seja válido
  REG(0x40004008) = 3;                   // liga entrada e saída
}
size_t Porta::write(const uint8_t *dados, size_t n) {
  for (size_t i = 0; i < n; i++) { while (UART_ESTADO & 1) {} UART_DADO = dados[i]; }
  return n;
}
size_t Porta::readBytes(char *destino, size_t n) {
  size_t i = 0;
  for (uint32_t t = ms; i < n && ms - t < prazo;)
    if (UART_ESTADO & 2) destino[i++] = (char)UART_DADO;
  return i;
}
