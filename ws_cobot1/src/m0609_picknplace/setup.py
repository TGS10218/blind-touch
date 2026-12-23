from setuptools import find_packages, setup

package_name = "m0609_picknplace"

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
    description="두산 M0609 pick and place 작업 (DRL 이식 + 절대/상대 왕복 실습)",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "picknplace = m0609_picknplace.picknplace:main",
            "picknplace_rel = m0609_picknplace.picknplace_rel:main",
            "picknplace_round = m0609_picknplace.picknplace_round:main",
        ],
    },
)
