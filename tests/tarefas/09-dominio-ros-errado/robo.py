"""O robô da simulação: um LiDAR parado publicando /entregador/scan a 10 Hz."""
import math

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import LaserScan


class Robo(Node):
    def __init__(self):
        super().__init__("entregador")
        self.pub = self.create_publisher(LaserScan, "/entregador/scan", 10)
        self.create_timer(0.1, self.publicar)

    def publicar(self):
        m = LaserScan(angle_min=-math.pi, angle_max=math.pi, angle_increment=math.pi / 180, range_min=0.1, range_max=12.0)
        m.header.frame_id = "laser"
        m.header.stamp = self.get_clock().now().to_msg()
        m.ranges = [2.0] * 360
        self.pub.publish(m)


rclpy.init()
rclpy.spin(Robo())
