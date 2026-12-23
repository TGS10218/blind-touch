import rclpy
from rclpy.executors import SingleThreadedExecutor
import threading
import time

def main():
    rclpy.init()
    node = rclpy.create_node('test_node')
    executor = SingleThreadedExecutor()
    executor.add_node(node)

    def bg_thread():
        try:
            executor.spin()
        except Exception as e:
            print(f"BG Thread Error: {e}")

    t = threading.Thread(target=bg_thread)
    t.start()

    time.sleep(1)
    print("Main thread calling spin_once...")
    try:
        executor.spin_once(timeout_sec=0.1)
    except Exception as e:
        print(f"Main Thread Error: {e}")

    rclpy.shutdown()
    t.join()

if __name__ == '__main__':
    main()
