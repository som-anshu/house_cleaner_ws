from setuptools import find_packages, setup

setup(
    name="house_cleaner_warehouse",
    version="0.1.0",
    packages=find_packages(),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/house_cleaner_warehouse"]),
        ("share/house_cleaner_warehouse", ["package.xml"]),
        ("share/house_cleaner_warehouse/config", [
            "config/stations.yaml",
            "config/warehouse_tags.yaml",
        ]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="koko",
    maintainer_email="koko@example.com",
    description="Warehouse AMR variant: RFID shelf inspection tour",
    license="MIT",
    entry_points={
        "console_scripts": [
            "warehouse_rfid_sim = house_cleaner_warehouse.warehouse_rfid_sim:main",
            "warehouse_inspector = house_cleaner_warehouse.warehouse_inspector:main",
        ],
    },
)
