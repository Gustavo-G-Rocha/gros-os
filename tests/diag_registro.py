#!/usr/bin/env python3
"""TEMPORÁRIO (k45): grava TF, scan, mapa local, plano, velocidade e avisos de uma execução do gros sim."""
import gzip, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import sim_sonda
saida = sys.argv[1]
if sim_sonda.MARCA not in os.environ:
    sim_sonda.entrar_no_ambiente(120)
pid = os.environ[sim_sonda.MARCA]
import rclpy
from rclpy.qos import QoSProfile, ReliabilityPolicy
from geometry_msgs.msg import TwistStamped
from nav_msgs.msg import Path
from nav2_msgs.msg import Costmap
from rcl_interfaces.msg import Log
from sensor_msgs.msg import LaserScan
from tf2_msgs.msg import TFMessage
import base64, zlib
rclpy.init(); no = rclpy.create_node("diag")
be = QoSProfile(depth=50, reliability=ReliabilityPolicy.BEST_EFFORT)
f = gzip.open(saida, "wt", compresslevel=3)
t = lambda s: s.sec + s.nanosec * 1e-9
def g(k, **d): d["k"] = k; d["w"] = round(time.time(), 4); f.write(json.dumps(d) + "\n")
def tf(m):
    for x in m.transforms:
        if x.child_frame_id in ("odom", "base_footprint", "base_link") and x.header.frame_id in ("map", "odom"):
            r, q = x.transform.translation, x.transform.rotation
            g("tf", t=t(x.header.stamp), p=x.header.frame_id, c=x.child_frame_id, v=[r.x, r.y, q.z, q.w])
def scan(m): g("scan", t=t(m.header.stamp), a0=m.angle_min, da=m.angle_increment, r=[None if r > 50 else round(r, 3) for r in m.ranges])
def mapa(n):
    def c(m): g(n, t=t(m.header.stamp), u=t(m.metadata.update_time), o=[m.metadata.origin.position.x, m.metadata.origin.position.y], n=[m.metadata.size_x, m.metadata.size_y], res=m.metadata.resolution, d=base64.b64encode(zlib.compress(bytes(m.data))).decode())
    return c
def plano(n):
    def c(m): g(n, t=t(m.header.stamp), f=m.header.frame_id, p=[[round(x.pose.position.x, 3), round(x.pose.position.y, 3)] for x in m.poses])
    return c
def vel(m): g("vel", t=t(m.header.stamp), v=[m.twist.linear.x, m.twist.angular.z])
def log(m):
    if m.level >= 30 or "ostmap" in m.msg or "path" in m.msg: g("log", t=t(m.stamp), n=m.name, l=m.level, m=m.msg)
no.create_subscription(TFMessage, "/tf", tf, be); no.create_subscription(LaserScan, "/scan", scan, be)
no.create_subscription(Costmap, "/local_costmap/costmap_raw", mapa("local"), 5); no.create_subscription(Costmap, "/global_costmap/costmap_raw", mapa("global"), 5)
no.create_subscription(Path, "/plan", plano("plan"), 5); no.create_subscription(Path, "/lookahead_collision_arc", plano("arco"), 5)
no.create_subscription(TwistStamped, "/cmd_vel", vel, be); no.create_subscription(Log, "/rosout", log, 50)
while os.path.exists(f"/proc/{pid}"):
    rclpy.spin_once(no, timeout_sec=0.2)
f.close(); print("diag: gravado", saida, os.path.getsize(saida), flush=True); os._exit(0)
