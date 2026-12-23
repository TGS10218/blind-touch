from setuptools import find_packages, setup

package_name = "syringe_inspection"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="임재범",
    maintainer_email="l.jaebeom@gmail.com",
    description="BLIND TOUCH — 시린지 활강력 검사 — 계약·판정·리플레이·세션 측정",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "inspection_node = syringe_inspection.inspection_node:main",
            "session_check = syringe_inspection.session_check:main",
            "replay_node = syringe_inspection.replay_node:main",
        ],
    },
)
