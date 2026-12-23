from glob import glob
import os
from setuptools import find_packages, setup

package_name = 'm0609_syringe_inspection'

setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.launch.py')),
        (os.path.join('share', package_name, 'config'), glob('config/*.yaml')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='rokey',
    maintainer_email='rokey@todo.todo',
    description='두산 M0609 실린지 촉각 품질검사, 5대 다원화 불량(Recycle/Discard) 분류 및 양품 트레이 보충 통합 제어 패키지',
    license='Apache-2.0',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'inspection_node = m0609_syringe_inspection.inspection_node:main',
            'judgment_node = m0609_syringe_inspection.judgment_node:main',
            'replay_node = m0609_syringe_inspection.replay_node:main',
            'generate_sample_data = m0609_syringe_inspection.generate_sample_data:main',
        ],
    },
)
