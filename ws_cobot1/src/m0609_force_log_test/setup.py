from setuptools import find_packages, setup

package_name = 'm0609_force_log_test'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='rokey',
    maintainer_email='alqp201@gmail.com',
    description='두산 M0609 force/torque log test 패키지',
    license='Apache-2.0',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'force_logger = m0609_force_log_test.force_publisher_logger:main',
            'force_visualizer = m0609_force_log_test.force_visualizer:main',
            'force_plotter = m0609_force_log_test.force_plotter:main',
        ],
    },
)
