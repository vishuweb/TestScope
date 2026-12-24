# The sample project: `examples/shop`

A small Java shop with 19 production classes and 12 test classes (19 tests). It does nothing useful as a shop. Every class exists to show one kind of dependency. If the Java looks unfamiliar, read [Java primer](JAVA_PRIMER.md) first.

## Production code (`src/main/java/com/shop`)

| Class | What it does | What it shows |
|---|---|---|
| `pricing/Discount` | Takes a percentage off a price | An ordinary change |
| `pricing/PriceRules` | Holds two constants | Constants are copied into other classes, so this class is never loaded |
| `pricing/TaxTable` | Reads tax rates from `tax.properties` once | Static setup and resource files |
| `order/OrderLine`, `order/Order` | Lines of an order and their sum | A record and lambdas |
| `order/Shipping` | Free above a limit, otherwise 4.99 | Uses a constant from `PriceRules` |
| `order/Invoice` | Discount, then tax, then shipping | A class with many dependencies |
| `payment/PaymentMethod` | Interface with a default method | Changing an interface |
| `payment/BasePayment`, `CardPayment`, `CashPayment` | Fees. `CashPayment` inherits everything | Inheritance and a newly added override |
| `catalog/Category` | Depth of a tree | Recursion |
| `catalog/SkuParser` | Fails immediately on `null` | Line coverage can report this method as not executed; class loading does not |
| `plugin/Exporter`, `CsvExporter`, `ExporterLoader` | Finds an exporter by name | Reflection, including a class that does not exist |
| `tool/ReportTool`, `ReportFormat` | A small program its test starts separately | A child Java process |
| `tool/LegacyExport` | Has no test | The "no recorded test loads this class" warning |

Prices are whole cents, so there is no rounding of decimals.

## Tests (`src/test/java/com/shop`)

| Test | Special feature |
|---|---|
| `OrderTest` | Contains a nested test class, `WhenEmpty` |
| `OrderTest`, `InvoiceTest` | Inherit setup from `support/OrderFixture` |
| `TaxTableTest` | Parameterised: one method, two sets of values |
| `ProductFileTest` | Reads `products.csv` and uses no production class |
| `ReportToolTest` | Starts a second Java process and checks what it prints |

`pom.xml` contains `<argLine>-Xmx256m</argLine>` on purpose. Many real projects set such options, and a recorder that needed that setting for itself would break them.

## Commands

Run them inside `examples/shop`:

```bash
mvn test                       # compile and run all 19 tests
mvn test -Dtest=DiscountTest   # one class
```

## See a load log yourself

After `mvn test`, run the small report program with class logging on:

```bash
java "-Xlog:class+load=info:file=load.log:none" -cp target/classes com.shop.tool.ReportTool 42
```

It prints `report:42`. In `load.log`, search for `com.shop`. You will find `ReportTool` and `ReportFormat`, and no other shop class. That list is the raw material of the whole tool. Delete `load.log` afterwards, because TestScope treats an unknown new file as a possible test input.
