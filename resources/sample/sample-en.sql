-- English sample set (i18n/GLOSSARY.md): run after sample.sql when the app starts in English
-- mode for the first time. Same rows and IDs, English names for the Korean ones.
UPDATE erp.supplier SET name = 'Hanbit Precision' WHERE supplier_id = 'S-KR-01';
UPDATE erp.supplier SET name = 'Daesung Cable'    WHERE supplier_id = 'S-KR-02';
UPDATE erp.item SET name = 'PCB board'              WHERE item_id = 'I-PCB';
UPDATE erp.item SET name = 'Power cable'            WHERE item_id = 'I-CAB';
UPDATE erp.item SET name = 'Magnet core'            WHERE item_id = 'I-MAG';
UPDATE erp.item SET name = 'Controller (finished)'  WHERE item_id = 'I-FG';
UPDATE crm.customer SET name = 'Seoul Electronics' WHERE cust_no = 'C-100';
UPDATE crm.claim SET subject = 'Controller power failure'  WHERE ticket_no = 'T-1';
UPDATE crm.claim SET subject = 'Damaged cable packaging'   WHERE ticket_no = 'T-2';
UPDATE crm.claim SET subject = 'PCB soldering defect'      WHERE ticket_no = 'T-3';
