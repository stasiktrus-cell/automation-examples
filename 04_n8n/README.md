# Сценарии для n8n / n8n workflow demos

Откройте новый workflow в n8n, выберите **Import from File** в меню редактора и загрузите один из JSON-файлов ниже. Нажмите **Execute workflow** и откройте результат последнего узла. Для запуска не нужны ключи, внешние сервисы или реальные данные.

In the n8n editor, choose **Import from File**, load either JSON file and click **Execute workflow**. Open the last node to see the output. Both demos use built-in sample data and require no credentials.

| Файл / File | Результат / Output |
| --- | --- |
| [Маршрутизация заявок / Lead routing](lead-routing.json) | Две заявки распределяются между продажами и поддержкой. Неизвестная тема и невалидные поля отправляются на ручную проверку. / Two leads are routed to sales or support. Two go to manual review. |
| [Сверка оплат / Invoice reconciliation](invoice-reconciliation.json) | Четыре платежа привязываются к счетам по ID. Один дубль пропускается, платёж с неизвестным ID счёта отправляется на проверку. / Four payments match by invoice ID. One duplicate is ignored and one unmatched payment goes to review. |

В сверке суммы заданы целыми копейками в BYN. Отрицательный остаток означает переплату. Если один ID платежа встречается с разными суммами или номерами счетов, все такие строки попадают на проверку.

Amounts are integer BYN minor units. A negative balance means overpayment. Rows with the same payment ID and conflicting amounts or invoice IDs go to review.

```sh
node --test 04_n8n/workflows.test.mjs
```
