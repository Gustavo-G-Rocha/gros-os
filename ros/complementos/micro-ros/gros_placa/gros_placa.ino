// GROS — placa como nó do ROS 2 (micro-ROS), pela porta USB. Serve na Arduino IDE e no PlatformIO: ver ../LEIA-ME.md.
//
// Publica um contador em /gros/placa uma vez por segundo. O LED acende quando o computador responde e a placa se
// reconecta sozinha se o cabo sair ou o agente reiniciar.
#ifdef PLATFORMIO
#include <Arduino.h>
#include <micro_ros_platformio.h>
#else
#include <Arduino.h>
#include <micro_ros_arduino.h>
#endif
#include <rcl/rcl.h>
#include <rclc/rclc.h>
#include <std_msgs/msg/int32.h>

#define DOMINIO 0            // o ROS_DOMAIN_ID do computador (gros ros domain)
#ifndef LED_BUILTIN
#define LED_BUILTIN 2        // ESP32 DevKit
#endif

rclc_support_t apoio;
rcl_node_t no;
rcl_publisher_t publicador;
std_msgs__msg__Int32 msg;

bool ligar() {
  rcl_allocator_t alocador = rcl_get_default_allocator();
  rcl_init_options_t opcoes = rcl_get_zero_initialized_init_options();
  no = rcl_get_zero_initialized_node();
  publicador = rcl_get_zero_initialized_publisher();
  if (rcl_init_options_init(&opcoes, alocador) != RCL_RET_OK) return false;
  bool certo = rcl_init_options_set_domain_id(&opcoes, DOMINIO) == RCL_RET_OK &&
               rclc_support_init_with_options(&apoio, 0, NULL, &opcoes, &alocador) == RCL_RET_OK;
  (void)! rcl_init_options_fini(&opcoes);
  return certo && rclc_node_init_default(&no, "gros_placa", "", &apoio) == RCL_RET_OK &&
         rclc_publisher_init_default(&publicador, &no, ROSIDL_GET_MSG_TYPE_SUPPORT(std_msgs, msg, Int32), "gros/placa") ==
             RCL_RET_OK;
}

void desligar() {
  // sem agente do outro lado: não espera a resposta dele
  rmw_context_t *contexto = rcl_context_get_rmw_context(&apoio.context);
  if (contexto) (void)! rmw_uros_set_context_entity_destroy_session_timeout(contexto, 0);
  (void)! rcl_publisher_fini(&publicador, &no);
  (void)! rcl_node_fini(&no);
  rclc_support_fini(&apoio);
}

void setup() {
#ifdef PLATFORMIO
  Serial.begin(115200);
  set_microros_serial_transports(Serial);
#else
  set_microros_transports();
#endif
  pinMode(LED_BUILTIN, OUTPUT);
}

void loop() {
  while (rmw_uros_ping_agent(200, 1) != RMW_RET_OK) delay(300);      // espera o micro_ros_agent
  if (ligar()) {
    digitalWrite(LED_BUILTIN, HIGH);
    while (rmw_uros_ping_agent(200, 5) == RMW_RET_OK) {
      msg.data++;
      if (rcl_publish(&publicador, &msg, NULL) != RCL_RET_OK) break;
      delay(1000);
    }
    digitalWrite(LED_BUILTIN, LOW);
  }
  desligar();
}
